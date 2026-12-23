"""Extraction tests: stub extractor, Pydantic AI schema, spend guard integration."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic_ai.models.test import TestModel

from scope_to_revenue.extraction import (
    PydanticAIExtractor,
    SpendCapExceeded,
    StubExtractor,
    build_extraction_prompt,
    create_extractor,
)
from scope_to_revenue.schemas import (
    Clause,
    ContractPolicy,
    ExtractedItem,
    ExtractionResult,
    InboundEmail,
    RateCardItem,
)


@pytest.fixture
def email() -> InboundEmail:
    return InboundEmail(
        rfc_message_id="<extract-1@northstarcoffee.example>",
        from_email="maya@northstarcoffee.example",
        from_name="Maya Lindqvist",
        to_email="studio@scope-to-revenue.example",
        subject="Two landing pages and Mailchimp setup",
        body_text=(
            "Hi! Could you build two landing pages and also set up Mailchimp for our new list? "
            "Also please schedule three social media posts. Could it be ready by "
            "September 30 at 5:00 PM ET?"
        ),
        received_at=datetime(2026, 9, 14, 14, 5, tzinfo=UTC),
    )


def test_extraction_schema_cannot_carry_money() -> None:
    banned = ("price", "cents", "amount", "fee", "total", "rush", "cost", "discount")
    for model in (ExtractionResult, ExtractedItem):
        for field_name in model.model_fields:
            assert not any(word in field_name.lower() for word in banned), (
                f"{model.__name__}.{field_name} looks like a money field"
            )


def test_prompt_omits_rate_card_prices(
    email: InboundEmail,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    prompt = build_extraction_prompt(email, contract=contract, clauses=clauses, rate_card=rate_card)
    rate_section = prompt.split("RATE CARD (names only):", 1)[1].split("EMAIL:", 1)[0]
    assert "SKU LANDING-PAGE: Landing Page (page)" in rate_section
    assert "35000" not in prompt
    assert "45000" not in prompt
    assert "$" not in rate_section
    # Contract clause refs are included so citations can reference them.
    assert "[1.1]" in prompt and "[2.2]" in prompt
    # Sender, subject, and body are included.
    assert "maya@northstarcoffee.example" in prompt
    assert "Two landing pages and Mailchimp setup" in prompt


def test_stub_extractor_handles_multiple_items_and_deadline(
    email: InboundEmail,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    result = StubExtractor().extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    skus = {item.sku_match for item in result.items}
    assert skus == {"LANDING-PAGE", "MAILCHIMP-SETUP", None}
    landing = next(item for item in result.items if item.sku_match == "LANDING-PAGE")
    assert landing.quantity == 2
    mailchimp = next(item for item in result.items if item.sku_match == "MAILCHIMP-SETUP")
    assert mailchimp.quantity == 1
    social = next(item for item in result.items if item.description.endswith("social media posts"))
    assert social.quantity == 3 and social.in_scope is True
    assert result.requested_deadline == datetime(2026, 9, 30, 21, 0, tzinfo=UTC)


def test_stub_extractor_fallback_for_unrecognized_email(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    odd = InboundEmail(
        rfc_message_id="<odd-1@northstarcoffee.example>",
        from_email="maya@northstarcoffee.example",
        to_email="studio@scope-to-revenue.example",
        subject="Custom illustration for the holiday menu",
        body_text="Could you draw a custom illustration of our espresso machine?",
        received_at=datetime(2026, 9, 14, 14, 5, tzinfo=UTC),
    )
    result = StubExtractor().extract(odd, contract=contract, clauses=clauses, rate_card=rate_card)
    assert len(result.items) == 1
    item = result.items[0]
    assert item.sku_match is None
    assert item.in_scope is False
    assert item.description == "Custom illustration for the holiday menu"
    assert result.requested_deadline is None


def test_stub_extractor_end_of_month_deadline(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    email = InboundEmail(
        rfc_message_id="<eom-1@northstarcoffee.example>",
        from_email="maya@northstarcoffee.example",
        to_email="studio@scope-to-revenue.example",
        subject="Newsletter banner",
        body_text="No huge rush, end of the month would be great for this banner.",
        received_at=datetime(2026, 9, 14, 14, 5, tzinfo=UTC),
    )
    result = StubExtractor().extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    assert result.requested_deadline == datetime(2026, 9, 30, 21, 0, tzinfo=UTC)


# ---------------------------------------------------------------------------
# PydanticAIExtractor (TestModel = no network, no spend)
# ---------------------------------------------------------------------------
def _test_model_output() -> dict:
    return {
        "summary": "One landing page",
        "requested_deadline": "2026-09-30T21:00:00Z",
        "items": [
            {
                "description": "Fall Roast landing page",
                "quantity": 1,
                "sku_match": "LANDING-PAGE",
                "in_scope": False,
                "clause_ref": "2.2",
            }
        ],
        "notes": "deterministic test model",
    }


class _RecordingGuard:
    def __init__(self, remaining: Decimal) -> None:
        self.remaining = remaining
        self.recorded: list[tuple[str, object]] = []

    def remaining_budget_usd(self) -> Decimal:
        return self.remaining

    def record(self, *, model: str, usage: object) -> None:
        self.recorded.append((model, usage))


def test_pydantic_ai_extractor_returns_schema_and_records_spend(
    email: InboundEmail,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    guard = _RecordingGuard(Decimal("1.00"))
    extractor = PydanticAIExtractor(
        TestModel(custom_output_args=_test_model_output()), spend_guard=guard
    )
    result = extractor.extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    assert isinstance(result, ExtractionResult)
    assert result.summary == "One landing page"
    assert result.items[0].sku_match == "LANDING-PAGE"
    assert len(guard.recorded) == 1
    assert guard.recorded[0][0] == "TestModel"


def test_pydantic_ai_extractor_refuses_when_spend_cap_exhausted(
    email: InboundEmail,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    guard = _RecordingGuard(Decimal("0"))
    extractor = PydanticAIExtractor(
        TestModel(custom_output_args=_test_model_output()), spend_guard=guard
    )
    with pytest.raises(SpendCapExceeded):
        extractor.extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    assert guard.recorded == []


def test_pydantic_ai_extractor_wraps_model_errors(
    email: InboundEmail,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    from scope_to_revenue.extraction import ExtractionError

    class BoomModel(TestModel):
        def __init__(self) -> None:
            super().__init__()

        def request(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider exploded")

        async def request_async(self, *args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("provider exploded")

    extractor = PydanticAIExtractor(BoomModel())
    with pytest.raises(ExtractionError, match="LLM extraction failed"):
        extractor.extract(email, contract=contract, clauses=clauses, rate_card=rate_card)


def test_create_extractor_uses_stub_without_llm_model(settings) -> None:
    assert isinstance(create_extractor(settings), StubExtractor)
