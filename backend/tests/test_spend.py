"""Daily LLM spend cap tests against Postgres (fail closed, integer micros)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from pydantic_ai.models.test import TestModel

from scope_to_revenue.extraction import PydanticAIExtractor, SpendCapExceeded
from scope_to_revenue.providers import ConsoleProvider
from scope_to_revenue.schemas import Clause, ContractPolicy, RateCardItem
from scope_to_revenue.spend import MICROS_PER_USD, PostgresSpendGuard


class _Usage:
    def __init__(self, input_tokens: int, output_tokens: int, cost: Decimal | None) -> None:
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.cost = cost


@pytest.mark.db
def test_spend_guard_records_integer_micros_and_enforces_cap(clean_db: str) -> None:
    guard = PostgresSpendGuard(
        clean_db,
        daily_cap_usd=Decimal("0.01"),
        input_usd_per_million=Decimal("3.00"),
        output_usd_per_million=Decimal("15.00"),
    )
    assert guard.spent_today_micros() == 0
    assert guard.remaining_budget_usd() == Decimal("0.010000")

    # 1000 input tokens * $3/M = 3000 micros; 1000 output * $15/M = 15000 micros.
    guard.record(model="test", usage=_Usage(1000, 1000, cost=None))
    assert guard.spent_today_micros() == 18_000
    assert guard.remaining_budget_usd() == Decimal("0.000000")  # 10,000 cap - 18,000 spent -> 0
    assert guard.spent_today_micros() > 10_000


@pytest.mark.db
def test_spend_guard_prefers_provider_reported_cost(clean_db: str) -> None:
    guard = PostgresSpendGuard(clean_db, daily_cap_usd=Decimal("1.00"))
    guard.record(model="test", usage=_Usage(500, 500, cost=Decimal("0.000250")))
    assert guard.spent_today_micros() == 250


@pytest.mark.db
def test_spend_guard_only_counts_current_utc_day(clean_db: str) -> None:
    guard = PostgresSpendGuard(clean_db, daily_cap_usd=Decimal("1.00"))
    guard.record(model="test", usage=_Usage(1_000_000, 0, cost=None))  # 3_000_000 micros ($3)
    now = datetime.now(UTC)
    tomorrow = now + timedelta(days=1)
    assert guard.spent_today_micros(now=now) == 3_000_000
    # Tomorrow's window is empty.
    day_start_tomorrow = tomorrow.replace(hour=0, minute=0, second=0, microsecond=0)
    future = day_start_tomorrow + timedelta(hours=1)
    assert guard.spent_today_micros(now=future) == 0


@pytest.mark.db
def test_extractor_makes_zero_model_calls_after_cap_is_reached(
    clean_db: str,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> None:
    guard = PostgresSpendGuard(clean_db, daily_cap_usd=Decimal("0.000001"))  # cap = 1 micro
    # Exhaust the cap with a recorded call.
    guard.record(model="test", usage=_Usage(1_000_000, 0, cost=None))
    assert guard.remaining_budget_usd() == 0

    extractor = PydanticAIExtractor(TestModel(), spend_guard=guard)
    email = (
        ConsoleProvider()
        .parse(
            {
                "rfc_message_id": "<spend-cap@northstarcoffee.example>",
                "from": "maya@northstarcoffee.example",
                "to": "studio@scope-to-revenue.example",
                "subject": "Landing page",
                "body_text": "Please build a landing page.",
            }
        )
        .email
    )
    assert email is not None
    with pytest.raises(SpendCapExceeded):
        extractor.extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    # No additional spend row was written because no call was made.
    assert guard.spent_today_micros() == 1_000_000 * 3


@pytest.mark.db
def test_real_llm_usage_is_recorded(clean_db: str, contract, clauses, rate_card) -> None:
    guard = PostgresSpendGuard(clean_db, daily_cap_usd=Decimal("1.00"))
    args = {
        "summary": "One page",
        "items": [
            {
                "description": "Landing page",
                "quantity": 1,
                "sku_match": "LANDING-PAGE",
                "in_scope": False,
                "clause_ref": "2.2",
            }
        ],
    }
    extractor = PydanticAIExtractor(TestModel(custom_output_args=args), spend_guard=guard)
    email = (
        ConsoleProvider()
        .parse(
            {
                "rfc_message_id": "<spend-ok@northstarcoffee.example>",
                "from": "maya@northstarcoffee.example",
                "to": "studio@scope-to-revenue.example",
                "subject": "Landing page",
                "body_text": "Please build a landing page.",
            }
        )
        .email
    )
    assert email is not None
    result = extractor.extract(email, contract=contract, clauses=clauses, rate_card=rate_card)
    assert result.summary == "One page"
    assert guard.spent_today_micros() > 0
    assert MICROS_PER_USD == 1_000_000
    assert guard.remaining_budget_usd() < Decimal("1.00")
