"""Webhook signature verification + provider payload normalization tests."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime

import pytest

from scope_to_revenue.config import Settings
from scope_to_revenue.providers import (
    AgentMailProvider,
    ConsoleProvider,
    ProviderPayloadError,
    ResendProvider,
    WebhookConfigError,
    WebhookVerificationError,
    parse_from_header,
    verify_provider_signature,
)
from scope_to_revenue.webhooks import compute_signature, verify_svix_signature

SECRET = "whsec_" + base64.b64encode(b"super-secret-signing-key-32bytes").decode()
RAW_BODY = json.dumps({"hello": "world"}).encode()


def _signed_headers(secret: str = SECRET, ts: int = 1_800_000_000) -> dict[str, str]:
    timestamp = str(ts)
    signature = compute_signature(
        svix_id="msg_123", timestamp=timestamp, raw_body=RAW_BODY, secret=secret
    )
    return {
        "svix-id": "msg_123",
        "svix-timestamp": timestamp,
        "svix-signature": f"v1,{signature} v1,other",
    }


# ---------------------------------------------------------------------------
# Svix verification
# ---------------------------------------------------------------------------
def test_valid_svix_signature_passes() -> None:
    headers = _signed_headers(ts=1_800_000_000)
    assert verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret=SECRET, now=1_800_000_010
    )


def test_header_lookup_is_case_insensitive() -> None:
    headers = {k.title(): v for k, v in _signed_headers().items()}
    assert verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret=SECRET, now=1_800_000_010
    )


def test_tampered_body_fails() -> None:
    assert not verify_svix_signature(
        raw_body=RAW_BODY + b" ", headers=_signed_headers(), secret=SECRET, now=1_800_000_010
    )


def test_wrong_secret_fails() -> None:
    other = "whsec_" + base64.b64encode(b"a-completely-different-secret-key").decode()
    assert not verify_svix_signature(
        raw_body=RAW_BODY, headers=_signed_headers(), secret=other, now=1_800_000_010
    )


def test_stale_timestamp_fails() -> None:
    headers = _signed_headers(ts=1_800_000_000)
    assert not verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret=SECRET, now=1_800_000_000 + 301
    )
    assert verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret=SECRET, now=1_800_000_000 + 300
    )


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"svix-id": "msg_123", "svix-timestamp": "abc", "svix-signature": "v1,x"},
        {"svix-id": "msg_123", "svix-timestamp": "1800000000", "svix-signature": "v2,abc"},
        {"svix-id": "", "svix-timestamp": "1800000000", "svix-signature": "v1,abc"},
    ],
)
def test_malformed_headers_fail_closed(headers: dict[str, str]) -> None:
    assert not verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret=SECRET, now=1_800_000_000
    )


def test_non_base64_secret_is_rejected() -> None:
    headers = _signed_headers()
    assert not verify_svix_signature(
        raw_body=RAW_BODY, headers=headers, secret="not base64!!", now=1_800_000_000
    )


def test_provider_signature_requires_configured_secret() -> None:
    settings = Settings(app_env="test", agentmail_webhook_secret=None)
    with pytest.raises(WebhookConfigError):
        verify_provider_signature(
            "agentmail", settings=settings, raw_body=RAW_BODY, headers=_signed_headers()
        )
    # Console provider needs no signature in dev/test.
    verify_provider_signature("console", settings=settings, raw_body=RAW_BODY, headers={})


def test_provider_signature_rejects_bad_and_accepts_good() -> None:
    settings = Settings(
        app_env="test",
        agentmail_webhook_secret=SECRET,
        resend_webhook_secret=SECRET,
    )
    good = _signed_headers()
    verify_provider_signature(
        "agentmail", settings=settings, raw_body=RAW_BODY, headers=good, now=1_800_000_010
    )
    verify_provider_signature(
        "resend", settings=settings, raw_body=RAW_BODY, headers=good, now=1_800_000_010
    )
    with pytest.raises(WebhookVerificationError):
        verify_provider_signature(
            "resend", settings=settings, raw_body=RAW_BODY, headers={}, now=1_800_000_010
        )


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def test_parse_from_header() -> None:
    name, email = parse_from_header("Maya Lindqvist <Maya@NorthstarCoffee.example>")
    assert name == "Maya Lindqvist"
    assert email == "maya@northstarcoffee.example"
    assert parse_from_header("maya@northstarcoffee.example") == (
        None,
        "maya@northstarcoffee.example",
    )
    with pytest.raises(ProviderPayloadError):
        parse_from_header("not-an-email")


# ---------------------------------------------------------------------------
# Console provider
# ---------------------------------------------------------------------------
def test_console_provider_normalizes_basic_payload() -> None:
    parsed = ConsoleProvider().parse(
        {
            "rfc_message_id": "<abc@test>",
            "from": "Maya <maya@northstarcoffee.example>",
            "to": "studio@scope-to-revenue.example",
            "subject": "Hi",
            "body_text": "Please add a landing page.",
            "received_at": "2026-09-14T14:05:00Z",
        }
    )
    assert parsed.email is not None
    email = parsed.email
    assert email.provider == "console"
    assert email.rfc_message_id == "<abc@test>"
    assert email.from_email == "maya@northstarcoffee.example"
    assert email.from_name == "Maya"
    assert email.received_at == datetime(2026, 9, 14, 14, 5, tzinfo=UTC)
    assert email.body_text == "Please add a landing page."


def test_console_provider_rejects_missing_fields() -> None:
    with pytest.raises(ProviderPayloadError):
        ConsoleProvider().parse({"from": "a@b.co", "to": "c@d.co", "body_text": "x"})
    with pytest.raises(ProviderPayloadError):
        ConsoleProvider().parse({"from": "a@b.co", "to": "c@d.co", "message_id": "<x@y>"})


def test_console_provider_preserves_headers_for_filtering() -> None:
    parsed = ConsoleProvider().parse(
        {
            "rfc_message_id": "<abc@test>",
            "from": "Maya <maya@northstarcoffee.example>",
            "to": "studio@scope-to-revenue.example",
            "body_text": "Hello",
            "headers": {"Auto-Submitted": "auto-replied"},
        }
    )
    assert parsed.email is not None
    assert parsed.email.raw_payload["headers"]["Auto-Submitted"] == "auto-replied"


# ---------------------------------------------------------------------------
# AgentMail provider
# ---------------------------------------------------------------------------
def _agentmail_payload(**message_overrides: object) -> dict:
    message = {
        "inbox_id": "inbox_1",
        "message_id": "<agentmail-123@agentmail.to>",
        "from_": ["Maya Lindqvist <maya@northstarcoffee.example>"],
        "to": ["studio@scope-to-revenue.example"],
        "subject": "Landing page",
        "text": "Can you build one landing page?",
        "timestamp": "2026-09-14T14:05:00Z",
    }
    message.update(message_overrides)
    return {
        "type": "event",
        "event_type": "message.received",
        "event_id": "evt_abc123",
        "message": message,
    }


def test_agentmail_provider_parses_documented_payload() -> None:
    parsed = AgentMailProvider(inbox_id="inbox_1").parse(_agentmail_payload())
    assert parsed.email is not None
    email = parsed.email
    assert email.provider == "agentmail"
    assert email.provider_message_id == "evt_abc123"
    assert email.rfc_message_id == "<agentmail-123@agentmail.to>"
    assert email.from_email == "maya@northstarcoffee.example"
    assert email.from_name == "Maya Lindqvist"
    assert email.to_email == "studio@scope-to-revenue.example"
    assert email.received_at == datetime(2026, 9, 14, 14, 5, tzinfo=UTC)


def test_agentmail_provider_ignores_other_events_and_other_inboxes() -> None:
    spam = _agentmail_payload()
    spam["event_type"] = "message.received.spam"
    parsed = AgentMailProvider().parse(spam)
    assert parsed.email is None and parsed.ignore_reason

    other_inbox = AgentMailProvider(inbox_id="inbox_other").parse(_agentmail_payload())
    assert other_inbox.email is None
    assert other_inbox.ignore_reason == "event is for a different AgentMail inbox"


def test_agentmail_provider_html_fallback_and_body_url() -> None:
    html_only = _agentmail_payload(text="", html="<p>Hello <b>Maya</b></p><p>Second line</p>")
    parsed = AgentMailProvider().parse(html_only)
    assert parsed.email is not None
    assert "Hello Maya" in parsed.email.body_text
    assert "Second line" in parsed.email.body_text

    body_url = _agentmail_payload(text="", html="", body_url="https://api.agentmail.to/v0/body")
    fetched_calls: list[str] = []

    def fetcher(url: str) -> dict:
        fetched_calls.append(url)
        return {"text": "Fetched from body_url"}

    parsed = AgentMailProvider(body_fetcher=fetcher).parse(body_url)
    assert parsed.email is not None
    assert parsed.email.body_text == "Fetched from body_url"
    assert fetched_calls == ["https://api.agentmail.to/v0/body"]


def test_agentmail_provider_accepts_from_field_string() -> None:
    payload = _agentmail_payload()
    payload["message"].pop("from_")
    payload["message"]["from"] = "Maya <maya@northstarcoffee.example>"
    parsed = AgentMailProvider().parse(payload)
    assert parsed.email is not None
    assert parsed.email.from_email == "maya@northstarcoffee.example"


def test_agentmail_provider_rejects_missing_body_or_message_id() -> None:
    with pytest.raises(ProviderPayloadError):
        AgentMailProvider().parse(_agentmail_payload(text="", html=""))
    with pytest.raises(ProviderPayloadError):
        AgentMailProvider().parse(_agentmail_payload(message_id=""))


# ---------------------------------------------------------------------------
# Resend provider
# ---------------------------------------------------------------------------
def _resend_payload(**data_overrides: object) -> dict:
    data = {
        "email_id": "56761188-7520-42d8-8898-ff6fc54ce618",
        "from": "maya@northstarcoffee.example",
        "to": ["studio@scope-to-revenue.example"],
        "subject": "Quick question",
        "message_id": "<resend-123@northstarcoffee.example>",
        "created_at": "2026-09-15T18:30:00Z",
    }
    data.update(data_overrides)
    return {"type": "email.received", "created_at": "2026-09-15T18:30:01Z", "data": data}


def test_resend_provider_fetches_body_with_api_key() -> None:
    calls: list[str] = []

    def fetcher(email_id: str) -> dict:
        calls.append(email_id)
        return {
            "text": "Fetched body",
            "headers": {"auto-submitted": "auto-replied"},
        }

    provider = ResendProvider(api_key="re_test_key", body_fetcher=fetcher)
    parsed = provider.parse(_resend_payload())
    assert parsed.email is not None
    email = parsed.email
    assert email.provider == "resend"
    assert email.from_email == "maya@northstarcoffee.example"
    assert email.to_email == "studio@scope-to-revenue.example"
    assert email.body_text == "Fetched body"
    assert email.provider_message_id == "56761188-7520-42d8-8898-ff6fc54ce618"
    assert calls == ["56761188-7520-42d8-8898-ff6fc54ce618"]
    assert email.raw_payload["headers"]["auto-submitted"] == "auto-replied"


def test_resend_provider_requires_api_key_when_body_absent() -> None:
    with pytest.raises(ProviderPayloadError):
        ResendProvider(api_key=None).parse(_resend_payload())
    # Inline text (e.g. test payload) needs no API call or key.
    parsed = ResendProvider(api_key=None).parse(_resend_payload(text="Inline body"))
    assert parsed.email is not None and parsed.email.body_text == "Inline body"


def test_resend_provider_ignores_other_event_types() -> None:
    payload = _resend_payload()
    payload["type"] = "email.delivered"
    parsed = ResendProvider(api_key="re_x").parse(payload)
    assert parsed.email is None
    assert "unsupported Resend event type" in (parsed.ignore_reason or "")
