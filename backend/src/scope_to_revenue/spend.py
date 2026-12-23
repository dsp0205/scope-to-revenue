"""Daily LLM spend guard backed by public.llm_spend_log.

Costs are stored as integer micro-USD (1 USD = 1,000,000 micros) to keep money
math exact. The guard fails closed: if the cap is exhausted, no model call is
made.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

import psycopg
from psycopg.rows import dict_row

MICROS_PER_USD = 1_000_000


def usd_to_micros(amount_usd: Decimal) -> int:
    if amount_usd < 0:
        raise ValueError("USD amount must be non-negative")
    return int((amount_usd * MICROS_PER_USD).to_integral_value(rounding=ROUND_CEILING))


def estimate_cost_micros(
    *,
    input_tokens: int,
    output_tokens: int,
    input_usd_per_million: Decimal,
    output_usd_per_million: Decimal,
) -> int:
    """Convert tokens to micro-USD with ceiling rounding (never undercount)."""
    input_micros = Decimal(input_tokens) * input_usd_per_million  # per 1M tokens == micros
    output_micros = Decimal(output_tokens) * output_usd_per_million
    return int((input_micros + output_micros).to_integral_value(rounding=ROUND_CEILING))


class PostgresSpendGuard:
    """Tracks actual spend per UTC day in Postgres and enforces the cap."""

    def __init__(
        self,
        database_url: str,
        *,
        daily_cap_usd: Decimal,
        input_usd_per_million: Decimal = Decimal("3.00"),
        output_usd_per_million: Decimal = Decimal("15.00"),
    ) -> None:
        self._database_url = database_url
        self._daily_cap_usd = daily_cap_usd
        self._cap_micros = usd_to_micros(daily_cap_usd)
        self._input_usd_per_million = input_usd_per_million
        self._output_usd_per_million = output_usd_per_million

    @property
    def daily_cap_usd(self) -> Decimal:
        return self._daily_cap_usd

    def spent_today_micros(self, *, now: datetime | None = None) -> int:
        now = (now or datetime.now(UTC)).astimezone(UTC)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        next_day = day_start + timedelta(days=1)
        with psycopg.connect(self._database_url, row_factory=dict_row) as conn:
            row = conn.execute(
                """
                select coalesce(sum(cost_micros), 0)::bigint as spent
                from public.llm_spend_log
                where created_at >= %s and created_at < %s
                """,
                (day_start, next_day),
            ).fetchone()
        return int(row["spent"]) if row else 0

    def remaining_budget_usd(self) -> Decimal:
        spent = self.spent_today_micros()
        remaining_micros = max(0, self._cap_micros - spent)
        return (Decimal(remaining_micros) / MICROS_PER_USD).quantize(Decimal("0.000001"))

    def cost_for_usage(self, usage: Any) -> tuple[int, int, int]:
        """Return (input_tokens, output_tokens, cost_micros) from a Pydantic AI usage."""
        input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
        output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
        reported_cost = getattr(usage, "cost", None)
        if reported_cost is not None:
            cost_micros = usd_to_micros(Decimal(reported_cost))
        else:
            cost_micros = estimate_cost_micros(
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                input_usd_per_million=self._input_usd_per_million,
                output_usd_per_million=self._output_usd_per_million,
            )
        return input_tokens, output_tokens, cost_micros

    def record(self, *, model: str, usage: Any) -> None:
        input_tokens, output_tokens, cost_micros = self.cost_for_usage(usage)
        with psycopg.connect(self._database_url) as conn:
            conn.execute(
                """
                insert into public.llm_spend_log (model, input_tokens, output_tokens, cost_micros)
                values (%s, %s, %s, %s)
                """,
                (model, input_tokens, output_tokens, cost_micros),
            )
            conn.commit()
