"""Email provider adapters (console stub, AgentMail, Resend).

Adapters only normalize inbound webhook payloads into ``InboundEmail``. They
never send email. Outgoing replies are draft-only and live in Postgres until the
owner copies or sends them from their own mail client.

Payload shapes are based on the public docs:
* AgentMail: ``event_type: "message.received"`` with a ``message`` object; the
  RFC Message-ID is ``message.message_id``; ``from_`` may be a list or string.
  Large bodies may be omitted and referenced by ``body_url``.
* Resend: ``type: "email.received"`` with metadata in ``data`` (no body). The
  body is fetched with ``GET https://api.resend.com/emails/receiving/{email_id}``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parseaddr
from typing import Any

from .config import Settings
from .filters import html_to_text
from .schemas import EMAIL_RE, InboundEmail
from .webhooks import verify_svix_signature

RESEND_RECEIVING_URL = "https://api.resend.com/emails/receiving"


class ProviderPayloadError(ValueError):
    """The provider payload is missing required fields or malformed."""


class WebhookVerificationError(Exception):
    """Webhook signature/secret check failed."""


class WebhookConfigError(WebhookVerificationError):
    """The webhook secret is not configured."""


@dataclass(frozen=True)
class ParsedWebhook:
    email: InboundEmail | None
    event_type: str | None = None
    ignore_reason: str | None = None


def _clean_email(value: str) -> str:
    _, address = parseaddr(value)
    address = (address or "").strip().lower()
    if not address or not EMAIL_RE.match(address):
        raise ProviderPayloadError(f"invalid email address in payload: {value!r}")
    return address


def parse_from_header(value: str) -> tuple[str | None, str]:
    """Return (display_name or None, normalized email) from a From-header value."""
    name, address = parseaddr(value)
    cleaned = (address or "").strip().lower()
    if not cleaned or not EMAIL_RE.match(cleaned):
        raise ProviderPayloadError(f"invalid From address: {value!r}")
    display = name.strip() or None
    return display, cleaned


def normalize_message_id(value: object) -> str:
    if not isinstance(value, str):
        raise ProviderPayloadError("missing RFC Message-ID")
    cleaned = value.strip()
    if len(cleaned) < 3 or len(cleaned) > 998 or "@" not in cleaned:
        raise ProviderPayloadError(f"invalid RFC Message-ID: {value!r}")
    return cleaned


def parse_timestamp(value: object) -> datetime:
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value, tz=UTC)
    if isinstance(value, str) and value.strip():
        text = value.strip()
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError as exc:
            raise ProviderPayloadError(f"invalid timestamp: {value!r}") from exc
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)
    raise ProviderPayloadError("missing received timestamp")


def _pick_first_address(value: object) -> str | None:
    """Pick the first address from a list/string payload field."""
    if isinstance(value, str):
        parts = [value]
    elif isinstance(value, (list, tuple)):
        parts = [part for part in value if isinstance(part, str)]
    else:
        return None
    for part in parts:
        _, address = parseaddr(part)
        address = (address or "").strip().lower()
        if address and EMAIL_RE.match(address):
            return address
    return None


def _header_map(value: object) -> dict[str, str]:
    result: dict[str, str] = {}
    if isinstance(value, dict):
        for key, val in value.items():
            if isinstance(key, str) and isinstance(val, (str, int, float)):
                result[key] = str(val)
    elif isinstance(value, list):
        for entry in value:
            if isinstance(entry, dict):
                name = entry.get("name")
                val = entry.get("value")
                if isinstance(name, str) and isinstance(val, (str, int, float)):
                    result[name] = str(val)
    return result


class ConsoleProvider:
    """Local development stub: accepts a simple JSON envelope, makes no API calls."""

    name = "console"

    def parse(self, payload: dict[str, Any]) -> ParsedWebhook:
        sender = payload.get("from") or payload.get("from_email")
        if not isinstance(sender, str):
            raise ProviderPayloadError("console payload requires 'from'")
        from_name, from_email = parse_from_header(sender)
        explicit_name = payload.get("from_name")
        if isinstance(explicit_name, str) and explicit_name.strip():
            from_name = explicit_name.strip()
        message_id = normalize_message_id(
            payload.get("rfc_message_id") or payload.get("message_id")
        )
        to_value = payload.get("to") or payload.get("to_email")
        to_email = _pick_first_address(to_value)
        if to_email is None:
            raise ProviderPayloadError("console payload requires 'to'")
        body = payload.get("body_text") or payload.get("text")
        if not isinstance(body, str) or not body.strip():
            raise ProviderPayloadError("console payload requires 'body_text' or 'text'")
        received_raw = payload.get("received_at") or payload.get("created_at")
        received_at = parse_timestamp(received_raw) if received_raw else datetime.now(UTC)
        subject = payload.get("subject")
        email = InboundEmail(
            rfc_message_id=message_id,
            from_email=from_email,
            from_name=from_name,
            to_email=to_email,
            subject=(subject if isinstance(subject, str) else "")[:500],
            body_text=body[:100_000],
            received_at=received_at,
            provider="console",
            provider_message_id=(
                str(payload["provider_message_id"]) if payload.get("provider_message_id") else None
            ),
            raw_payload={k: v for k, v in payload.items() if k != "headers"}
            | ({"headers": _header_map(payload.get("headers"))} if payload.get("headers") else {}),
        )
        return ParsedWebhook(email=email, event_type="message.received")


def _http_get(url: str, *, api_key: str | None = None) -> dict[str, Any]:
    import httpx

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    response = httpx.get(url, headers=headers, timeout=20.0, follow_redirects=True)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict):
        raise ProviderPayloadError("body fetch did not return a JSON object")
    return data


class AgentMailProvider:
    """AgentMail ``message.received`` webhook adapter (Svix-signed)."""

    name = "agentmail"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        inbox_id: str | None = None,
        body_fetcher: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self._api_key = api_key
        self._inbox_id = inbox_id
        self._body_fetcher = body_fetcher or (lambda url: _http_get(url, api_key=self._api_key))

    def parse(self, payload: dict[str, Any]) -> ParsedWebhook:
        event_type = payload.get("event_type")
        if event_type != "message.received":
            return ParsedWebhook(
                email=None,
                event_type=str(event_type) if event_type else None,
                ignore_reason=f"unsupported AgentMail event_type: {event_type!r}",
            )
        message = payload.get("message")
        if not isinstance(message, dict):
            raise ProviderPayloadError("AgentMail payload missing message object")
        if self._inbox_id and message.get("inbox_id") not in (None, self._inbox_id):
            return ParsedWebhook(
                email=None,
                event_type=event_type,
                ignore_reason="event is for a different AgentMail inbox",
            )

        from_value = message.get("from") or message.get("from_")
        if isinstance(from_value, list):
            from_value = from_value[0] if from_value else None
        if not isinstance(from_value, str):
            raise ProviderPayloadError("AgentMail payload missing sender")
        from_name, from_email = parse_from_header(from_value)
        to_email = _pick_first_address(message.get("to")) or _pick_first_address(
            message.get("reply_to")
        )
        if to_email is None:
            raise ProviderPayloadError("AgentMail payload missing recipient")
        message_id = normalize_message_id(
            message.get("message_id") or message.get("rfc_message_id")
        )

        body = message.get("text") or message.get("extracted_text")
        if not (isinstance(body, str) and body.strip()):
            html = message.get("html") or message.get("extracted_html")
            if isinstance(html, str) and html.strip():
                body = html_to_text(html)
        if not (isinstance(body, str) and body.strip()):
            body_url = message.get("body_url") or payload.get("body_url")
            if isinstance(body_url, str) and body_url:
                fetched = self._body_fetcher(body_url)
                candidate = fetched.get("text") or fetched.get("html") or ""
                body = html_to_text(candidate) if candidate else ""
        if not (isinstance(body, str) and body.strip()):
            raise ProviderPayloadError("AgentMail message has no usable text body")

        received_raw = (
            message.get("timestamp") or message.get("created_at") or payload.get("created_at")
        )
        email = InboundEmail(
            rfc_message_id=message_id,
            from_email=from_email,
            from_name=from_name,
            to_email=to_email,
            subject=str(message.get("subject") or "")[:500],
            body_text=body[:100_000],
            received_at=parse_timestamp(received_raw),
            provider="agentmail",
            provider_message_id=(str(payload["event_id"]) if payload.get("event_id") else None),
            raw_payload=payload,
        )
        return ParsedWebhook(email=email, event_type="message.received")


class ResendProvider:
    """Resend ``email.received`` webhook adapter (Svix-signed, body via API)."""

    name = "resend"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        body_fetcher: Callable[[str], dict[str, Any]] | None = None,
    ) -> None:
        self._api_key = api_key
        self._body_fetcher = body_fetcher or (
            lambda email_id: _http_get(f"{RESEND_RECEIVING_URL}/{email_id}", api_key=self._api_key)
        )

    def parse(self, payload: dict[str, Any]) -> ParsedWebhook:
        event_type = payload.get("type")
        if event_type != "email.received":
            return ParsedWebhook(
                email=None,
                event_type=str(event_type) if event_type else None,
                ignore_reason=f"unsupported Resend event type: {event_type!r}",
            )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise ProviderPayloadError("Resend payload missing data object")
        from_header = data.get("from")
        if not isinstance(from_header, str):
            raise ProviderPayloadError("Resend payload missing sender")
        from_name, from_email = parse_from_header(from_header)
        to_email = _pick_first_address(data.get("to"))
        if to_email is None:
            raise ProviderPayloadError("Resend payload missing recipient")
        message_id = normalize_message_id(data.get("message_id"))

        body = data.get("text")
        fetched: dict[str, Any] | None = None
        if not (isinstance(body, str) and body.strip()):
            email_id = data.get("email_id")
            if not isinstance(email_id, str) or not email_id:
                raise ProviderPayloadError("Resend payload missing email_id")
            if not self._api_key:
                raise ProviderPayloadError(
                    "RESEND_API_KEY is required to fetch the received email body"
                )
            fetched = self._body_fetcher(email_id)
            fetched_body = fetched.get("text")
            if not (isinstance(fetched_body, str) and fetched_body.strip()):
                html = fetched.get("html")
                fetched_body = html_to_text(html) if isinstance(html, str) else ""
            body = fetched_body
        if not (isinstance(body, str) and body.strip()):
            raise ProviderPayloadError("Resend received email has no usable text body")

        fetched_headers = _header_map((fetched or {}).get("headers"))
        raw_payload: dict[str, Any] = dict(payload)
        if fetched_headers:
            raw_payload["headers"] = fetched_headers
        created = data.get("created_at") or payload.get("created_at")
        email = InboundEmail(
            rfc_message_id=message_id,
            from_email=from_email,
            from_name=from_name,
            to_email=to_email,
            subject=str(data.get("subject") or "")[:500],
            body_text=body[:100_000],
            received_at=parse_timestamp(created),
            provider="resend",
            provider_message_id=str(data["email_id"]),
            raw_payload=raw_payload,
        )
        return ParsedWebhook(email=email, event_type="email.received")


def verify_provider_signature(
    provider: str,
    *,
    settings: Settings,
    raw_body: bytes,
    headers: Mapping[str, str],
    now: float | None = None,
) -> None:
    """Raise WebhookConfigError/WebhookVerificationError when invalid."""
    if provider == "console":
        return
    if provider == "agentmail":
        secret = settings.agentmail_webhook_secret
    elif provider == "resend":
        secret = settings.resend_webhook_secret
    else:
        raise WebhookVerificationError(f"unknown email provider: {provider!r}")
    if not secret:
        raise WebhookConfigError(f"webhook secret for {provider} is not configured")
    if not verify_svix_signature(raw_body=raw_body, headers=headers, secret=secret, now=now):
        raise WebhookVerificationError("invalid or stale webhook signature")


def build_provider(
    settings: Settings, provider: str | None = None
) -> ConsoleProvider | AgentMailProvider | ResendProvider:
    selected = provider or settings.email_provider
    if selected == "console":
        return ConsoleProvider()
    if selected == "agentmail":
        return AgentMailProvider(
            api_key=settings.agentmail_api_key, inbox_id=settings.agentmail_inbox_id
        )
    if selected == "resend":
        return ResendProvider(api_key=settings.resend_api_key)
    raise ValueError(f"unknown email provider: {selected!r}")
