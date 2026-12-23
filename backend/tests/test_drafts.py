"""Deterministic reply-draft rendering tests (pure, no DB)."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from scope_to_revenue.drafts import (
    format_money,
    render_decision_draft,
    render_follow_up_draft,
)
from scope_to_revenue.schemas import PricingLine


def _items() -> list[PricingLine]:
    return [
        PricingLine(
            line_no=1,
            sku="LANDING-PAGE",
            description="Fall Roast landing page",
            quantity=1,
            unit_price_cents=35000,
            line_total_cents=35000,
            pricing_status="priced",
            in_scope=False,
            clause_ref="2.2",
            rush_eligible=True,
        ),
        PricingLine(
            line_no=2,
            sku=None,
            description="Two social posts",
            quantity=2,
            pricing_status="included",
            in_scope=True,
            clause_ref="1.1",
        ),
    ]


def _render(decision: str, **overrides: object):
    kwargs: dict[str, object] = {
        "decision": decision,
        "client_name": "Northstar Coffee",
        "contact_name": "Maya Lindqvist",
        "contract_title": "Monthly Brand & Web Retainer",
        "summary": "Fall Roast landing page.",
        "items": _items(),
        "subtotal_cents": 35000,
        "rush_fee_cents": 8750,
        "total_cents": 43750,
        "rush_applied": True,
        "rush_fee_bps": 2500,
        "rush_threshold_business_hours": 48,
        # Rendered in the contract timezone, matching Repository.stage_decision.
        "requested_deadline": datetime(2026, 9, 17, 9, 0, tzinfo=ZoneInfo("America/New_York")),
        "agency_name": "Scope & Ledger Studio",
    }
    kwargs.update(overrides)
    return render_decision_draft(**kwargs)  # type: ignore[arg-type]


def test_format_money_uses_integer_cents() -> None:
    assert format_money(0) == "$0.00"
    assert format_money(43750) == "$437.50"
    assert format_money(123456789) == "$1,234,567.89"
    assert format_money(100, "EUR") == "EUR 1.00"


def test_quote_draft_itemizes_prices_and_rush_fee() -> None:
    draft = _render("quote")
    assert draft.subject == "Quote: Fall Roast landing page"
    assert "Hi Maya," in draft.body
    assert "- Fall Roast landing page: 1 x $350.00 = $350.00" in draft.body
    assert "- Two social posts: included in your retainer, no charge" in draft.body
    assert "Subtotal: $350.00" in draft.body
    assert "Rush fee (25% - requested deadline is under 48 business hours): $87.50" in draft.body
    assert "Total: $437.50" in draft.body
    assert 'reply "Approved"' in draft.body
    assert "Requested delivery: Thursday, September 17 at 9:00 AM EDT." in draft.body


def test_quote_without_rush_or_deadline_omits_extra_lines() -> None:
    draft = _render("quote", rush_applied=False, rush_fee_cents=0, total_cents=35000, requested_deadline=None)
    assert "Rush fee" not in draft.body
    assert "Requested delivery" not in draft.body
    assert "Total: $350.00" in draft.body


def test_absorb_draft_logs_full_list_value_and_itemization() -> None:
    draft = _render("absorb")
    assert draft.subject == "Re: Fall Roast landing page"
    assert "goodwill gesture at no charge" in draft.body
    assert "full list value of $437.50" in draft.body
    assert "- Fall Roast landing page: 1 x $350.00 = $350.00" in draft.body


def test_park_draft_mentions_next_month_and_full_list_value() -> None:
    draft = _render("park")
    assert "park this for next month's planning cycle" in draft.body
    assert "full list value of this request is $437.50" in draft.body
    assert "What we are holding:" in draft.body


def test_unpriced_manual_item_is_marked_awaiting_manual_pricing() -> None:
    manual = PricingLine(
        line_no=1,
        sku=None,
        description="Podcast edit",
        quantity=1,
        unit_price_cents=None,
        line_total_cents=None,
        pricing_status="manual_pricing_required",
        in_scope=False,
        rush_eligible=False,
    )
    draft = _render("quote", items=[manual], subtotal_cents=0, rush_fee_cents=0, total_cents=0)
    assert "- Podcast edit: awaiting manual pricing" in draft.body


def test_follow_up_draft_states_quote_and_approval_prompt() -> None:
    draft = render_follow_up_draft(
        contact_name="Maya Lindqvist",
        summary="Fall Roast landing page.",
        total_cents=43750,
        agency_name="Scope & Ledger Studio",
    )
    assert draft.subject == "Following up: Fall Roast landing page"
    assert "Hi Maya," in draft.body
    assert "fell" not in draft.body  # deterministic wording stays stable
    assert "came to $437.50" in draft.body
    assert 'reply "Approved"' in draft.body
