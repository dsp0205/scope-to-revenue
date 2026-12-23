"""Pure-Python pricing and rush-fee tests (no database, no LLM)."""

from __future__ import annotations

from datetime import UTC, datetime, time
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from scope_to_revenue.extraction import StubExtractor
from scope_to_revenue.pipeline import build_scenario_email, load_scenarios
from scope_to_revenue.pricing import (
    audit_extraction,
    business_seconds_between,
    reprice_lines,
    round_half_up_bps,
)
from scope_to_revenue.schemas import (
    Clause,
    ContractPolicy,
    ExtractedItem,
    ExtractionResult,
    PricingLine,
    RateCardItem,
)

ET = ZoneInfo("America/New_York")


def _extract_and_audit(
    *,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
    extraction: ExtractionResult,
    received_at: datetime,
    from_email: str = "maya@northstarcoffee.example",
):
    return audit_extraction(
        extraction=extraction,
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        received_at=received_at,
        from_email=from_email,
    )


# ---------------------------------------------------------------------------
# Business-hours / rush math
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        # Monday 10:00 -> 11:00 ET = 1h
        (datetime(2026, 9, 14, 10, 0, tzinfo=ET), datetime(2026, 9, 14, 11, 0, tzinfo=ET), 3600),
        # Monday 16:00 -> Tuesday 10:00 ET = 1h Monday + 1h Tuesday
        (datetime(2026, 9, 14, 16, 0, tzinfo=ET), datetime(2026, 9, 15, 10, 0, tzinfo=ET), 7200),
        # Friday 16:00 -> Monday 10:00 ET = 1h Friday + 1h Monday (weekend excluded)
        (datetime(2026, 9, 18, 16, 0, tzinfo=ET), datetime(2026, 9, 21, 10, 0, tzinfo=ET), 7200),
        # Before and after business hours clamp to the window
        (datetime(2026, 9, 14, 6, 0, tzinfo=ET), datetime(2026, 9, 14, 20, 0, tzinfo=ET), 8 * 3600),
        # Weekend only = 0
        (datetime(2026, 9, 19, 10, 0, tzinfo=ET), datetime(2026, 9, 20, 15, 0, tzinfo=ET), 0),
        # End before start = 0
        (datetime(2026, 9, 14, 12, 0, tzinfo=ET), datetime(2026, 9, 14, 11, 0, tzinfo=ET), 0),
    ],
)
def test_business_seconds_between(start: datetime, end: datetime, expected: int) -> None:
    actual = business_seconds_between(
        start.astimezone(UTC),
        end.astimezone(UTC),
        timezone="America/New_York",
        start_time=time(9, 0),
        end_time=time(17, 0),
    )
    assert actual == expected


def test_business_seconds_requires_aware_datetimes() -> None:
    with pytest.raises(ValueError):
        business_seconds_between(
            datetime(2026, 9, 14, 10, 0),
            datetime(2026, 9, 14, 11, 0),
            timezone="America/New_York",
            start_time=time(9, 0),
            end_time=time(17, 0),
        )


def test_rush_business_hours_monday_to_thursday_morning_is_under_48() -> None:
    # Monday 10:05 ET -> Thursday 09:00 ET = 6h55m + 8h + 8h = 22h55m
    start = datetime(2026, 9, 14, 14, 5, tzinfo=UTC)
    end = datetime(2026, 9, 17, 13, 0, tzinfo=UTC)
    seconds = business_seconds_between(
        start, end, timezone="America/New_York", start_time=time(9, 0), end_time=time(17, 0)
    )
    assert seconds == 6 * 3600 + 55 * 60 + 8 * 3600 + 8 * 3600
    assert seconds < 48 * 3600


def test_round_half_up_bps_exact_integer_cents() -> None:
    assert round_half_up_bps(35000, 2500) == 8750
    assert round_half_up_bps(45000, 2500) == 11250
    assert round_half_up_bps(0, 2500) == 0
    # 0.5 cent rounds up, 1.5 cents rounds up
    assert round_half_up_bps(1, 5000) == 1
    assert round_half_up_bps(3, 5000) == 2
    assert round_half_up_bps(2, 5000) == 1
    # No floating point drift: 3333 bps of 10001 cents = 3333.3333 -> 3333
    assert round_half_up_bps(10001, 3333) == 3333
    assert isinstance(round_half_up_bps(35000, 2500), int)


def test_round_half_up_bps_rejects_negative() -> None:
    with pytest.raises(ValueError):
        round_half_up_bps(-1, 2500)
    with pytest.raises(ValueError):
        round_half_up_bps(100, -1)


# ---------------------------------------------------------------------------
# Golden scenarios: expected pricing from backend/fixtures/scenarios.json
# ---------------------------------------------------------------------------
def test_golden_scenarios_match_expected_pricing(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    scenarios = load_scenarios()
    assert set(scenarios) == {
        "standard_add_on",
        "rush_deadline",
        "mismatched_sender",
        "unlisted_request",
    }
    extractor = StubExtractor()
    for scenario in scenarios.values():
        email = build_scenario_email(scenario)
        extraction = extractor.extract(
            email, contract=contract, clauses=clauses, rate_card=rate_card
        )
        audit = audit_extraction(
            extraction=extraction,
            contract=contract,
            clauses=clauses,
            rate_card=rate_card,
            received_at=email.received_at,
            from_email=email.from_email,
        )
        expected = scenario.expected

        assert audit.sender_mismatch is expected["sender_mismatch"], scenario.id
        if expected.get("sender_mismatch_detail_contains"):
            for part in expected["sender_mismatch_detail_contains"]:
                assert audit.sender_mismatch_detail and part in audit.sender_mismatch_detail
        if expected["requested_deadline"] is None:
            assert audit.requested_deadline is None, scenario.id
        else:
            assert audit.requested_deadline == datetime.fromisoformat(
                expected["requested_deadline"].replace("Z", "+00:00")
            ), scenario.id
        assert audit.rush_applied is expected["rush_fee_applies"], scenario.id
        assert audit.has_manual_items is expected["has_manual_items"], scenario.id
        assert audit.subtotal_cents == expected["subtotal_cents"], scenario.id
        assert audit.rush_fee_cents == expected["rush_fee_cents"], scenario.id
        assert audit.total_cents == expected["total_cents"], scenario.id
        assert audit.total_cents == audit.subtotal_cents + audit.rush_fee_cents

        assert len(audit.items) == len(expected["items"]), scenario.id
        for line, expected_item in zip(audit.items, expected["items"], strict=True):
            assert line.description == expected_item["description"], scenario.id
            assert line.sku == expected_item["sku"], scenario.id
            assert line.quantity == expected_item["quantity"], scenario.id
            assert line.in_scope is expected_item["in_scope"], scenario.id
            assert line.pricing_status == expected_item["pricing_status"], scenario.id
            assert line.clause_ref == expected_item["clause_ref"], scenario.id
            assert line.unit_price_cents == expected_item["unit_price_cents"], scenario.id
            assert line.line_total_cents == expected_item["line_total_cents"], scenario.id


# ---------------------------------------------------------------------------
# Guardrail: never invent a price for an unlisted item
# ---------------------------------------------------------------------------
def test_unlisted_sku_is_flagged_manual_and_never_priced(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Launch a mobile app",
        items=[ExtractedItem(description="Mobile app build", quantity=1, sku_match="MOBILE-APP")],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.total_cents == 0
    assert audit.has_manual_items is True
    line = audit.items[0]
    assert line.pricing_status == "manual_pricing_required"
    assert line.sku is None
    assert line.unit_price_cents is None
    assert line.line_total_cents is None


def test_mixed_known_and_unknown_items_keeps_manual_line_unpriced(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Landing page + podcast editing",
        items=[
            ExtractedItem(
                description="Fall landing page",
                quantity=2,
                sku_match="LANDING-PAGE",
                clause_ref="2.2",
            ),
            ExtractedItem(
                description="Podcast editing",
                quantity=3,
                sku_match="PODCAST-EDIT",
                clause_ref="2.1",
            ),
        ],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert [line.pricing_status for line in audit.items] == ["priced", "manual_pricing_required"]
    assert audit.items[0].line_total_cents == 70000
    assert audit.items[1].unit_price_cents is None
    assert audit.subtotal_cents == 70000
    assert audit.has_manual_items is True


def test_in_scope_claim_requires_real_in_scope_clause(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    # Claiming in_scope while citing an out_of_scope clause must NOT make it free.
    extraction = ExtractionResult(
        summary="Landing page claimed as included",
        items=[
            ExtractedItem(
                description="Landing page",
                quantity=1,
                sku_match=None,
                in_scope=True,
                clause_ref="2.2",
            ),
            ExtractedItem(
                description="Landing page with sku",
                quantity=1,
                sku_match="LANDING-PAGE",
                in_scope=True,
                clause_ref="2.2",
            ),
        ],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.items[0].pricing_status == "manual_pricing_required"
    assert audit.items[1].pricing_status == "priced"
    assert audit.items[1].line_total_cents == 35000
    assert audit.subtotal_cents == 35000


def test_in_scope_with_valid_clause_is_included_without_price(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Two social posts",
        items=[
            ExtractedItem(
                description="Two social posts",
                quantity=2,
                sku_match=None,
                in_scope=True,
                clause_ref="1.1",
            )
        ],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.items[0].pricing_status == "included"
    assert audit.items[0].unit_price_cents is None
    assert audit.total_cents == 0
    assert audit.has_manual_items is False


def test_unknown_clause_ref_is_dropped_and_sku_must_exist(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Ghost ref",
        items=[
            ExtractedItem(
                description="Landing page", quantity=1, sku_match="LANDING-PAGE", clause_ref="9.9"
            )
        ],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.items[0].pricing_status == "priced"
    assert audit.items[0].clause_ref is None
    assert audit.clause_refs == []


def test_inactive_rate_card_item_is_not_used(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    inactive = [item.model_copy(update={"active": False}) for item in rate_card]
    extraction = ExtractionResult(
        summary="Landing page",
        items=[ExtractedItem(description="Landing page", quantity=1, sku_match="LANDING-PAGE")],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=inactive,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.items[0].pricing_status == "manual_pricing_required"


# ---------------------------------------------------------------------------
# Rush edge cases
# ---------------------------------------------------------------------------
def test_naive_deadline_is_interpreted_in_contract_timezone(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Landing page",
        requested_deadline=datetime(2026, 9, 17, 9, 0),  # naive: 09:00 in America/New_York
        items=[ExtractedItem(description="Landing page", quantity=1, sku_match="LANDING-PAGE")],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 5, tzinfo=UTC),
    )
    assert audit.requested_deadline == datetime(2026, 9, 17, 13, 0, tzinfo=UTC)
    assert audit.rush_applied is True
    assert audit.rush_fee_cents == 8750


def test_deadline_after_48_business_hours_has_no_rush_fee(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    received_at = datetime(2026, 9, 14, 14, 5, tzinfo=UTC)  # Monday 10:05 ET
    extraction = ExtractionResult(
        summary="Landing page",
        requested_deadline=datetime(2026, 9, 17, 13, 1, tzinfo=UTC),  # Thursday 09:01 ET (22h56m)
        items=[ExtractedItem(description="Landing page", quantity=1, sku_match="LANDING-PAGE")],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=received_at,
    )
    # Still under 48 business hours (Mon 10:05 -> Thu 09:01 = 22h56m)
    assert audit.rush_applied is True

    # Exactly 48 business hours later: Tue Sep 22 10:05 ET = 14:05 UTC
    # (Mon 6h55m + Tue-Fri 32h + Mon 8h + Tue 1h05m = 48h00m).
    extraction2 = extraction.model_copy(
        update={"requested_deadline": datetime(2026, 9, 22, 14, 5, tzinfo=UTC)}
    )
    audit2 = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction2,
        received_at=received_at,
    )
    assert audit2.rush_applied is False
    assert audit2.rush_fee_cents == 0


def test_rush_fee_excludes_manual_priced_and_non_rush_eligible_lines(
    contract: ContractPolicy,
) -> None:
    lines = [
        PricingLine(
            line_no=1,
            sku="LANDING-PAGE",
            description="Rush-eligible page",
            quantity=1,
            unit_price_cents=35000,
            line_total_cents=35000,
            pricing_status="priced",
            in_scope=False,
            rush_eligible=True,
        ),
        PricingLine(
            line_no=2,
            sku="NON-RUSH",
            description="Non-rush add-on",
            quantity=1,
            unit_price_cents=10000,
            line_total_cents=10000,
            pricing_status="priced",
            in_scope=False,
            rush_eligible=False,
        ),
        PricingLine(
            line_no=3,
            sku=None,
            description="Human-priced podcast edit",
            quantity=1,
            unit_price_cents=20000,
            line_total_cents=20000,
            pricing_status="manual_priced",
            in_scope=False,
            rush_eligible=False,
        ),
        PricingLine(
            line_no=4,
            sku=None,
            description="Included social posts",
            quantity=2,
            pricing_status="included",
            in_scope=True,
            rush_eligible=False,
        ),
    ]
    subtotal, rush_fee, total = reprice_lines(lines, contract=contract, rush_applied=True)
    assert subtotal == 65000
    assert rush_fee == 8750  # 25% of 35000 only
    assert total == 73750
    # No rush -> fee is zero
    assert reprice_lines(lines, contract=contract, rush_applied=False) == (65000, 0, 65000)


def test_manual_only_request_has_no_rush_fee(
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    extraction = ExtractionResult(
        summary="Podcast editing",
        requested_deadline=datetime(2026, 9, 15, 13, 0, tzinfo=UTC),
        items=[ExtractedItem(description="Podcast edit", quantity=1, clause_ref="2.1")],
    )
    audit = _extract_and_audit(
        contract=contract,
        clauses=clauses,
        rate_card=rate_card,
        extraction=extraction,
        received_at=datetime(2026, 9, 14, 14, 0, tzinfo=UTC),
    )
    assert audit.rush_applied is True
    assert audit.rush_fee_cents == 0
    assert audit.total_cents == 0
    assert audit.has_manual_items is True


def test_usd_helpers_use_integer_micros() -> None:
    from scope_to_revenue.spend import estimate_cost_micros, usd_to_micros

    assert usd_to_micros(Decimal("1.00")) == 1_000_000
    assert usd_to_micros(Decimal("0.000001")) == 1
    assert usd_to_micros(Decimal("0.0000001")) == 1  # ceiling, never undercount
    cost = estimate_cost_micros(
        input_tokens=1_000_000,
        output_tokens=1_000_000,
        input_usd_per_million=Decimal("3.00"),
        output_usd_per_million=Decimal("15.00"),
    )
    assert cost == 18_000_000
