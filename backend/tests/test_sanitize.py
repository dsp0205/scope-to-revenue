"""Sanitization and input-bound tests for inbound text and manual prices."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from scope_to_revenue.sanitize import sanitize_json, sanitize_text
from scope_to_revenue.schemas import (
    MAX_MANUAL_UNIT_PRICE_CENTS,
    DecisionInput,
    ExtractedItem,
    InboundEmail,
)


def test_sanitize_text_removes_nul_and_control_chars_but_keeps_whitespace() -> None:
    assert sanitize_text("a\x00b\x01c\x07d\x7f") == "abcd"
    assert sanitize_text("line1\nline2\tindented\r\n") == "line1\nline2\tindented\r\n"
    assert sanitize_text("Maya\x00 Lindqvist") == "Maya Lindqvist"


def test_sanitize_json_recurses_dicts_lists_and_keys() -> None:
    dirty = {"a\x00": ["x\x00y", {"nested": "z\x01"}], "n": 3, "flag": True}
    assert sanitize_json(dirty) == {
        "a": ["xy", {"nested": "z"}],
        "n": 3,
        "flag": True,
    }


def test_inbound_email_and_extraction_sanitize_before_storage() -> None:
    email = InboundEmail(
        rfc_message_id="<id\x00@example.com>",
        from_email="maya@northstarcoffee.example",
        from_name="Maya\x00 Lindqvist",
        to_email="studio@scope-to-revenue.example",
        subject="Hi\x00 there",
        body_text="Hello\x00\x01 world",
        received_at="2026-09-14T14:05:00Z",
        provider_message_id="prov\x00id",
        raw_payload={"body": "raw\x00data"},
    )
    assert email.rfc_message_id == "<id@example.com>"
    assert email.from_name == "Maya Lindqvist"
    assert email.subject == "Hi there"
    assert email.body_text == "Hello world"
    assert email.provider_message_id == "provid"
    assert email.raw_payload == {"body": "rawdata"}

    item = ExtractedItem(description="Land\x00ing page", sku_match="LAND\x00ING")
    assert item.description == "Landing page"
    assert item.sku_match == "LANDING"


@pytest.mark.parametrize("bad_price", [True, False, -1, 1.5, "100", MAX_MANUAL_UNIT_PRICE_CENTS + 1])
def test_decision_input_rejects_bad_manual_prices(bad_price: object) -> None:
    with pytest.raises(ValidationError):
        DecisionInput(decision="quote", manual_prices={"item-1": bad_price})


def test_decision_input_accepts_zero_and_cap_and_sanitizes_note() -> None:
    decision = DecisionInput(
        decision="quote",
        manual_prices={"item-1": 0, "item-2": MAX_MANUAL_UNIT_PRICE_CENTS},
        note="ok\x00then",
    )
    assert decision.manual_prices == {"item-1": 0, "item-2": MAX_MANUAL_UNIT_PRICE_CENTS}
    assert decision.note == "okthen"
