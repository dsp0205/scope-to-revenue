"""Inbound email pre-filters and HTML fallback extraction (no AI involved)."""

from __future__ import annotations

import re
from html.parser import HTMLParser

from .schemas import InboundEmail

_AUTOMATED_LOCAL_RE = re.compile(
    r"^(?:no-?reply|do-?not-?reply|mailer-daemon|postmaster|notifications?|bounces?|"
    r"receipts?|newsletters?|marketing|alerts?)(?:[+._-].*)?$",
    re.IGNORECASE,
)
_AUTOMATED_SUBJECT_RE = re.compile(
    r"^(?:auto(?:matic)?[ -]?reply|out of (?:the )?office|undeliverable|"
    r"delivery status notification|mail delivery (?:failed|subsystem)|"
    r"we(?:'ve)? received your (?:order|payment)|your receipt|newsletter)",
    re.IGNORECASE,
)
_HEADER_CHECKS = (
    ("auto-submitted", lambda v: v.strip().lower() not in ("", "no")),
    ("list-unsubscribe", lambda v: bool(v.strip())),
    ("precedence", lambda v: v.strip().lower() in ("bulk", "list", "junk")),
)


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: object) -> None:
        if tag in self._SKIP:
            self._skipping += 1
        if tag in ("br", "p", "div", "li", "tr"):
            self._parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1
        if tag in ("p", "div", "li", "tr"):
            self._parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self._parts.append(data)

    def text(self) -> str:
        raw = "".join(self._parts).replace("\xa0", " ")
        lines = [re.sub(r"[ \t]+", " ", line).strip() for line in raw.splitlines()]
        return "\n".join(line for line in lines if line).strip()


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    parser.close()
    return parser.text()


def _find_headers(email: InboundEmail) -> dict[str, str]:
    """Look for a headers mapping in the provider payload (shallow + resend data)."""
    raw = email.raw_payload if isinstance(email.raw_payload, dict) else {}
    candidates: list[object] = [raw.get("headers")]
    data = raw.get("data")
    if isinstance(data, dict):
        candidates.append(data.get("headers"))
    message = raw.get("message")
    if isinstance(message, dict):
        candidates.append(message.get("headers"))
    headers: dict[str, str] = {}
    for candidate in candidates:
        if isinstance(candidate, dict):
            for key, value in candidate.items():
                if isinstance(key, str):
                    headers[key.lower()] = str(value)
    return headers


def classify_inbound_email(email: InboundEmail) -> tuple[bool, str | None]:
    """Return (accepted, ignore_reason). Automated senders/subjects are ignored."""
    local_part = email.from_email.split("@", 1)[0]
    if _AUTOMATED_LOCAL_RE.match(local_part):
        return False, "automated sender address (no-reply/newsletter/receipt pattern)"
    if _AUTOMATED_SUBJECT_RE.match(email.subject.strip()):
        return False, "automated subject (auto-reply/receipt/out-of-office pattern)"
    headers = _find_headers(email)
    for name, is_automated in _HEADER_CHECKS:
        value = headers.get(name)
        if value and is_automated(value):
            return False, f"automated header {name}: {value.strip()[:80]}"
    if not email.body_text.strip():
        return False, "empty body"
    return True, None
