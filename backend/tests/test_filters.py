"""Automated-email pre-filter and HTML-to-text fallback tests (pure, no DB)."""

from __future__ import annotations

from datetime import UTC, datetime

from scope_to_revenue.filters import classify_inbound_email, html_to_text
from scope_to_revenue.schemas import InboundEmail


def _email(**overrides: object) -> InboundEmail:
    payload: dict[str, object] = {
        "rfc_message_id": "<filter-1@northstarcoffee.example>",
        "from_email": "maya@northstarcoffee.example",
        "from_name": "Maya Lindqvist",
        "to_email": "studio@scope-to-revenue.example",
        "subject": "One landing page",
        "body_text": "Could you build a landing page?",
        "received_at": datetime(2026, 9, 14, 14, 5, tzinfo=UTC),
    }
    payload.update(overrides)
    return InboundEmail(**payload)


def test_human_request_is_accepted() -> None:
    accepted, reason = classify_inbound_email(_email())
    assert accepted is True
    assert reason is None


def test_automated_sender_local_parts_are_ignored() -> None:
    for local in ("no-reply", "noreply+alerts", "do-not-reply", "mailer-daemon", "notifications"):
        accepted, reason = classify_inbound_email(_email(from_email=f"{local}@example.com"))
        assert accepted is False, local
        assert "automated sender" in (reason or "")


def test_automated_subjects_are_ignored() -> None:
    for subject in ("Auto-Reply: out of office", "Out of Office", "Your receipt #123", "Newsletter"):
        accepted, reason = classify_inbound_email(_email(subject=subject))
        assert accepted is False, subject
        assert "automated subject" in (reason or "")


def test_automated_headers_in_provider_payload_are_ignored() -> None:
    payloads = [
        {"headers": {"Auto-Submitted": "auto-replied"}},
        {"headers": {"List-Unsubscribe": "<mailto:unsubscribe@example.com>"}},
        {"headers": {"Precedence": "bulk"}},
        {"data": {"headers": {"auto-submitted": "auto-generated"}}},
        {"message": {"headers": {"List-Unsubscribe": "<https://example.com/unsub>"}}},
    ]
    for raw_payload in payloads:
        accepted, reason = classify_inbound_email(_email(raw_payload=raw_payload))
        assert accepted is False, raw_payload
        assert "automated header" in (reason or "")


def test_auto_submitted_no_header_is_not_automated() -> None:
    accepted, _ = classify_inbound_email(_email(raw_payload={"headers": {"Auto-Submitted": "no"}}))
    assert accepted is True


def test_whitespace_only_body_is_ignored_but_whitespace_is_invalid_by_schema() -> None:
    # Pydantic strips nothing, so a whitespace body reaches the filter.
    accepted, reason = classify_inbound_email(_email(body_text="   \n\t "))
    assert accepted is False
    assert reason == "empty body"


def test_html_to_text_strips_scripts_styles_heads_and_normalizes_space() -> None:
    html = (
        "<html><head><title>Secret</title><style>.x{display:none}</style>"
        "<script>alert('x')</script></head>"
        "<body><p>Hello   <b>Maya</b>,</p><div>One landing&nbsp;page &amp; setup</div>"
        "<ul><li>Item A</li><li>Item B</li></ul></body></html>"
    )
    text = html_to_text(html)
    assert "Secret" not in text
    assert "alert" not in text
    assert "display:none" not in text
    assert "Hello Maya," in text
    assert "One landing page & setup" in text
    assert "Item A" in text and "Item B" in text
