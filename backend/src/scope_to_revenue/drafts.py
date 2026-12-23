"""Deterministic reply-draft rendering. Drafts are staged, never auto-sent."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from .schemas import Decision, PricingLine


@dataclass(frozen=True)
class DraftContent:
    subject: str
    body: str


def format_money(cents: int, currency: str = "USD") -> str:
    amount = (Decimal(cents) / Decimal(100)).quantize(Decimal("0.01"))
    return f"${amount:,.2f}" if currency == "USD" else f"{currency} {amount:,.2f}"


def _first_name(contact_name: str) -> str:
    cleaned = contact_name.strip()
    return cleaned.split()[0] if cleaned else "there"


def _bps_percent(bps: int) -> str:
    percent = Decimal(bps) / Decimal(100)
    return f"{percent.normalize():f}%"


def _item_lines(items: list[PricingLine], currency: str) -> list[str]:
    lines: list[str] = []
    for item in items:
        if item.pricing_status == "included":
            lines.append(f"- {item.description}: included in your retainer, no charge")
        elif item.pricing_status in ("priced", "manual_priced"):
            unit = format_money(item.unit_price_cents or 0, currency)
            total = format_money(item.line_total_cents or 0, currency)
            lines.append(f"- {item.description}: {item.quantity} x {unit} = {total}")
        else:
            lines.append(f"- {item.description}: awaiting manual pricing")
    return lines


def _deadline_phrase(deadline: datetime | None) -> str:
    if deadline is None:
        return ""
    clock = deadline.strftime("%I:%M %p").lstrip("0")
    zone = deadline.strftime("%Z")
    return f" Requested delivery: {deadline:%A, %B} {deadline.day} at {clock} {zone}."


def render_decision_draft(
    *,
    decision: Decision,
    client_name: str,
    contact_name: str,
    contract_title: str,
    summary: str,
    items: list[PricingLine],
    subtotal_cents: int,
    rush_fee_cents: int,
    total_cents: int,
    rush_applied: bool,
    rush_fee_bps: int,
    rush_threshold_business_hours: int,
    requested_deadline: datetime | None,
    agency_name: str,
    currency: str = "USD",
) -> DraftContent:
    """Render the founder-approved reply for Quote, Goodwill, or Park."""
    first = _first_name(contact_name)
    topic = summary.strip().rstrip(".") or "your request"
    signature = f"Best,\n{agency_name}"

    if decision == "quote":
        subject = f"Quote: {topic}"
        lines = [
            f"Hi {first},",
            "",
            "Thanks for the note - happy to help with this.",
            "",
            f"Because this falls outside the {contract_title}, here is a quick quote based on "
            "our add-on rate card:",
            "",
            *_item_lines(items, currency),
            "",
            f"Subtotal: {format_money(subtotal_cents, currency)}",
        ]
        if rush_applied:
            lines.append(
                f"Rush fee ({_bps_percent(rush_fee_bps)} - requested deadline is under "
                f"{rush_threshold_business_hours} business hours): "
                f"{format_money(rush_fee_cents, currency)}"
            )
        lines.extend(
            [
                f"Total: {format_money(total_cents, currency)}",
                _deadline_phrase(requested_deadline).strip(),
                "",
                'If that works for you, just reply "Approved" and we will get it on the '
                "calendar. No work starts until you approve.",
                "",
                signature,
            ]
        )
        body = "\n".join(line for line in lines if line is not None)
        return DraftContent(subject=subject, body=body)

    if decision == "absorb":
        subject = f"Re: {topic}"
        value = format_money(total_cents, currency)
        body = "\n".join(
            [
                f"Hi {first},",
                "",
                "Thanks for the note - happy to help with this.",
                "",
                "Good news: we can take this on as a goodwill gesture at no charge this time. "
                f"We have noted the full list value of {value} as a goodwill investment in "
                "our partnership.",
                "",
                "Here is what is covered:",
                *_item_lines(items, currency),
                "",
                "We will get started and keep you posted.",
                "",
                signature,
            ]
        )
        return DraftContent(subject=subject, body=body)

    # park
    subject = f"Re: {topic}"
    value = format_money(total_cents, currency)
    body = "\n".join(
        [
            f"Hi {first},",
            "",
            "Thanks for thinking of us - we want to give this the attention it deserves.",
            "",
            "We are going to park this for next month's planning cycle and follow up then. "
            f"For planning, the full list value of this request is {value}.",
            "",
            "What we are holding:",
            *_item_lines(items, currency),
            "",
            "If timing changes, just reply and we will move it up.",
            "",
            signature,
        ]
    )
    return DraftContent(subject=subject, body=body)


def render_follow_up_draft(
    *,
    contact_name: str,
    summary: str,
    total_cents: int,
    agency_name: str,
    currency: str = "USD",
) -> DraftContent:
    """48-hour follow-up draft for a quote that has not been approved yet."""
    first = _first_name(contact_name)
    topic = summary.strip().rstrip(".") or "your request"
    subject = f"Following up: {topic}"
    body = "\n".join(
        [
            f"Hi {first},",
            "",
            "Just floating this back to the top of your inbox. The quote for "
            f"{topic.lower()} came to {format_money(total_cents, currency)}.",
            "",
            'If you would like to move ahead, reply "Approved" and we will get started. '
            "Happy to adjust the scope if that helps.",
            "",
            "Best,",
            agency_name,
        ]
    )
    return DraftContent(subject=subject, body=body)
