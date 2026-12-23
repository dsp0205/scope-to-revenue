"""Deterministic pricing and rush-fee math. Pure Python — no LLM, no I/O.

The LLM only proposes extracted items (description, quantity, optional SKU match,
optional clause reference). Every number that reaches the database is computed here.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from .schemas import (
    AuditResult,
    Clause,
    ContractPolicy,
    ExtractionResult,
    PricingLine,
    RateCardItem,
)

BUSINESS_WEEKDAYS = frozenset({0, 1, 2, 3, 4})  # Monday-Friday


def round_half_up_bps(amount_cents: int, bps: int) -> int:
    """Apply a basis-point rate to integer cents, rounding half up. 2500 bps = 25%."""
    if amount_cents < 0 or bps < 0:
        raise ValueError("amount_cents and bps must be non-negative")
    return (amount_cents * bps + 5_000) // 10_000


def business_seconds_between(
    start: datetime,
    end: datetime,
    *,
    timezone: str,
    start_time: time,
    end_time: time,
    weekdays: frozenset[int] = BUSINESS_WEEKDAYS,
) -> int:
    """Seconds of business time between two instants, clamped to business windows.

    Business days are Monday-Friday (no holiday calendar yet). Each day contributes
    the overlap of [start, end] with [start_time, end_time] in the contract timezone.
    Returns 0 when end <= start.
    """
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("start and end must be timezone-aware")
    if end <= start:
        return 0

    tz = ZoneInfo(timezone)
    local_start = start.astimezone(tz)
    local_end = end.astimezone(tz)

    total_seconds = 0
    day: date = local_start.date()
    last_day: date = local_end.date()
    while day <= last_day:
        if day.weekday() in weekdays:
            window_start = datetime.combine(day, start_time, tzinfo=tz)
            window_end = datetime.combine(day, end_time, tzinfo=tz)
            overlap_start = max(window_start, local_start)
            overlap_end = min(window_end, local_end)
            if overlap_end > overlap_start:
                total_seconds += int(
                    (overlap_end.astimezone(UTC) - overlap_start.astimezone(UTC)).total_seconds()
                )
        day += timedelta(days=1)
    return total_seconds


def _normalize_deadline(deadline: datetime | None, contract: ContractPolicy) -> datetime | None:
    if deadline is None:
        return None
    if deadline.tzinfo is None:
        # Naive deadlines are interpreted in the contract's timezone.
        deadline = deadline.replace(tzinfo=ZoneInfo(contract.timezone))
    return deadline.astimezone(UTC)


def _manual_line(
    line_no: int, description: str, quantity: int, clause_ref: str | None
) -> PricingLine:
    return PricingLine(
        line_no=line_no,
        sku=None,
        description=description,
        quantity=quantity,
        unit_price_cents=None,
        line_total_cents=None,
        pricing_status="manual_pricing_required",
        in_scope=False,
        clause_ref=clause_ref,
        rush_eligible=False,
    )


def audit_extraction(
    *,
    extraction: ExtractionResult,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
    received_at: datetime,
    from_email: str,
) -> AuditResult:
    """Turn an extraction into priced lines using ONLY contract + rate card data."""
    if received_at.tzinfo is None:
        raise ValueError("received_at must be timezone-aware")
    received_at = received_at.astimezone(UTC)

    clause_by_ref = {c.ref: c for c in clauses if c.contract_id == contract.id}
    active_rates = {r.sku.upper(): r for r in rate_card if r.active}

    lines: list[PricingLine] = []
    for line_no, item in enumerate(extraction.items, start=1):
        ref = item.clause_ref.strip() if item.clause_ref else None
        clause = clause_by_ref.get(ref) if ref else None
        valid_ref = clause.ref if clause else None
        sku = item.sku_match.strip().upper() if item.sku_match else None
        rate = active_rates.get(sku) if sku else None

        # "In scope" is only accepted when it cites a real in_scope clause of this
        # contract AND the item is not a listed rate-card SKU. A rate-card match is
        # always priced: an LLM/prompt-injection claim of "in scope" cannot waive a
        # known add-on price.
        in_scope_verified = bool(item.in_scope and clause and clause.category == "in_scope")

        if rate is not None:
            lines.append(
                PricingLine(
                    line_no=line_no,
                    sku=rate.sku,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price_cents=rate.unit_price_cents,
                    line_total_cents=item.quantity * rate.unit_price_cents,
                    pricing_status="priced",
                    in_scope=False,
                    clause_ref=valid_ref,
                    rush_eligible=rate.rush_eligible,
                )
            )
        elif in_scope_verified:
            lines.append(
                PricingLine(
                    line_no=line_no,
                    sku=None,
                    description=item.description,
                    quantity=item.quantity,
                    unit_price_cents=None,
                    line_total_cents=None,
                    pricing_status="included",
                    in_scope=True,
                    clause_ref=valid_ref,
                    rush_eligible=False,
                )
            )
        else:
            lines.append(_manual_line(line_no, item.description, item.quantity, valid_ref))

    deadline = _normalize_deadline(extraction.requested_deadline, contract)
    business_seconds: int | None = None
    rush_applied = False
    if deadline is not None:
        business_seconds = business_seconds_between(
            received_at,
            deadline,
            timezone=contract.timezone,
            start_time=contract.business_hours_start,
            end_time=contract.business_hours_end,
        )
        rush_applied = business_seconds < contract.rush_threshold_business_hours * 3600

    subtotal_cents, rush_fee_cents, total_cents = reprice_lines(
        lines, contract=contract, rush_applied=rush_applied
    )

    sender_mismatch = from_email.strip().lower() != contract.signatory_email.strip().lower()
    sender_mismatch_detail = (
        f"From address {from_email} does not match the contract signatory "
        f"{contract.signatory_email} ({contract.signatory_name})."
        if sender_mismatch
        else None
    )

    clause_refs = sorted({line.clause_ref for line in lines if line.clause_ref})
    return AuditResult(
        items=lines,
        subtotal_cents=subtotal_cents,
        rush_fee_cents=rush_fee_cents,
        total_cents=total_cents,
        rush_applied=rush_applied,
        business_seconds_to_deadline=business_seconds,
        has_manual_items=any(line.pricing_status == "manual_pricing_required" for line in lines),
        sender_mismatch=sender_mismatch,
        sender_mismatch_detail=sender_mismatch_detail,
        requested_deadline=deadline,
        clause_refs=clause_refs,
        summary=extraction.summary,
    )


def reprice_lines(
    lines: list[PricingLine], *, contract: ContractPolicy, rush_applied: bool
) -> tuple[int, int, int]:
    """Recompute (subtotal, rush_fee, total) from line snapshots.

    The rush fee applies only to rate-card priced lines flagged rush_eligible.
    Human-priced (manual_priced) lines are excluded; the owner can include any rush
    premium in the manual price.
    """
    subtotal = sum(
        line.line_total_cents or 0
        for line in lines
        if line.pricing_status in ("priced", "manual_priced")
    )
    rush_fee = 0
    if rush_applied:
        rush_eligible_subtotal = sum(
            line.line_total_cents or 0
            for line in lines
            if line.pricing_status == "priced" and line.rush_eligible
        )
        rush_fee = round_half_up_bps(rush_eligible_subtotal, contract.rush_fee_bps)
    return subtotal, rush_fee, subtotal + rush_fee
