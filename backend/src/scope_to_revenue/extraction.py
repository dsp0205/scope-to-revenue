"""Email extraction: LLM (Pydantic AI) or the deterministic demo extractor.

Neither extractor ever computes a price. They only return an ExtractionResult
(description, quantity, optional SKU match, optional clause reference, optional
deadline). pricing.audit_extraction turns that into money using the rate card.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Protocol
from zoneinfo import ZoneInfo

os.environ.setdefault("PYDANTIC_AI_NO_BANNER", "1")
os.environ.setdefault("PYDANTIC_AI_NO_VERSION_CHECK", "1")

from pydantic_ai import Agent, UsageLimits  # noqa: E402
from pydantic_ai.models import Model  # noqa: E402

from .config import Settings  # noqa: E402
from .schemas import (  # noqa: E402
    Clause,
    ContractPolicy,
    ExtractedItem,
    ExtractionResult,
    InboundEmail,
    RateCardItem,
)


class ExtractionError(RuntimeError):
    """Raised when extraction cannot produce a usable result."""


class SpendCapExceeded(ExtractionError):
    """Raised before an LLM call when the daily spend cap is exhausted."""


class SpendGuard(Protocol):
    """Tracks actual LLM spend against a hard daily dollar cap."""

    def remaining_budget_usd(self) -> Decimal: ...

    def record(self, *, model: str, usage: Any) -> None: ...


class Extractor(Protocol):
    def extract(
        self,
        email: InboundEmail,
        *,
        contract: ContractPolicy,
        clauses: list[Clause],
        rate_card: list[RateCardItem],
    ) -> ExtractionResult: ...


# ---------------------------------------------------------------------------
# Deterministic demo extractor
# ---------------------------------------------------------------------------
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}
_MONTHS = {
    "January": 1,
    "February": 2,
    "March": 3,
    "April": 4,
    "May": 5,
    "June": 6,
    "July": 7,
    "August": 8,
    "September": 9,
    "October": 10,
    "November": 11,
    "December": 12,
}
_DEADLINE_RE = re.compile(
    r"(?:(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),?\s+)?"
    r"(?P<month>January|February|March|April|May|June|July|August|September|October|November|December)"
    r"\s+(?P<day>\d{1,2})(?:,\s*(?P<year>\d{4}))?"
    r"(?:\s+at)?\s+(?P<hour>\d{1,2})(?::(?P<minute>\d{2}))?\s*(?P<ampm>AM|PM)?"
    r"(?:\s*(?P<tz>ET|EST|EDT))?\b",
    re.IGNORECASE,
)
_SOCIAL_RE = re.compile(
    r"\b(?P<qty>one|two|three|four|five|\d+)?\s*social media posts?\b", re.IGNORECASE
)
_LANDING_RE = re.compile(
    r"\b(?:(?P<qty>one|two|three|four|five|\d+)\s+)?(?:a\s+|an\s+)?(?:\w+\s+){0,2}landing pages?\b",
    re.IGNORECASE,
)
_MAILCHIMP_RE = re.compile(r"\bmailchimp\b", re.IGNORECASE)


def _first_clause_ref(
    clauses: list[Clause], category: str, keywords: tuple[str, ...] = ()
) -> str | None:
    candidates = sorted((c for c in clauses if c.category == category), key=lambda c: c.sort_order)
    for keyword in keywords:
        for clause in candidates:
            haystack = f"{clause.heading} {clause.body}".lower()
            if re.search(rf"\b{re.escape(keyword)}\b", haystack):
                return clause.ref
    return candidates[0].ref if candidates else None


def _next_occurrence(month: int, day: int, year: int, *, tz: ZoneInfo, now_local: datetime) -> int:
    try:
        candidate = date(year, month, day)
    except ValueError:
        return year
    if candidate < now_local.date():
        return year + 1
    return year


def _parse_deadline(text: str, email: InboundEmail, contract: ContractPolicy) -> datetime | None:
    tz = ZoneInfo(contract.timezone)
    received_local = email.received_at.astimezone(tz)
    match = _DEADLINE_RE.search(text)
    if match:
        month = _MONTHS[match.group("month").capitalize()]
        day = int(match.group("day"))
        year = (
            int(match.group("year"))
            if match.group("year")
            else _next_occurrence(month, day, received_local.year, tz=tz, now_local=received_local)
        )
        hour = int(match.group("hour"))
        minute = int(match.group("minute") or 0)
        ampm = (match.group("ampm") or "").upper()
        if ampm:
            hour = hour % 12 + (12 if ampm == "PM" else 0)
        try:
            local = datetime(year, month, day, hour, minute, tzinfo=tz)
        except ValueError:
            return None
        return local.astimezone(UTC)

    if "end of the month" in text.lower():
        next_month = (received_local.date().replace(day=28) + timedelta(days=4)).replace(day=1)
        last_day = next_month - timedelta(days=1)
        local = datetime.combine(last_day, time(17, 0), tzinfo=tz)
        return local.astimezone(UTC)
    return None


class StubExtractor:
    """Deterministic extractor for the four demo scenarios and simple keyword emails.

    Used when no LLM_MODEL is configured (local dev, tests, public demo). It is NOT
    intended for arbitrary production email; set LLM_MODEL to enable Pydantic AI.
    """

    def extract(
        self,
        email: InboundEmail,
        *,
        contract: ContractPolicy,
        clauses: list[Clause],
        rate_card: list[RateCardItem],
    ) -> ExtractionResult:
        body = f"{email.subject}\n{email.body_text}"
        lower = body.lower()
        items: list[ExtractedItem] = []

        out_of_scope_ref = _first_clause_ref(clauses, "out_of_scope", ("rate", "fee", "add-on"))
        general_out_ref = _first_clause_ref(clauses, "out_of_scope")
        in_scope_ref = _first_clause_ref(clauses, "in_scope")

        # Landing pages (out of scope, priced per page).
        landing = _LANDING_RE.search(lower)
        if landing:
            raw_qty = (landing.group("qty") or "one").lower()
            qty = int(raw_qty) if raw_qty.isdigit() else _NUMBER_WORDS.get(raw_qty, 1)
            description = "Landing page"
            if "fall roast" in lower:
                description = "Fall Roast campaign landing page"
            elif "partner event" in lower:
                description = "Partner event landing page"
            elif "holiday market" in lower:
                description = "Holiday market landing page"
            items.append(
                ExtractedItem(
                    description=description,
                    quantity=qty,
                    sku_match="LANDING-PAGE",
                    in_scope=False,
                    clause_ref=out_of_scope_ref,
                )
            )

        # Mailchimp setup (out of scope, priced per setup).
        if _MAILCHIMP_RE.search(lower) and any(k in lower for k in ("setup", "set up", "set-up")):
            items.append(
                ExtractedItem(
                    description="Mailchimp setup",
                    quantity=1,
                    sku_match="MAILCHIMP-SETUP",
                    in_scope=False,
                    clause_ref=out_of_scope_ref,
                )
            )

        # Social media posts (covered by the retainer).
        social = _SOCIAL_RE.search(email.body_text)
        if social:
            raw_qty = (social.group("qty") or "one").lower()
            qty = int(raw_qty) if raw_qty.isdigit() else _NUMBER_WORDS.get(raw_qty, 1)
            label = raw_qty.capitalize() if not raw_qty.isdigit() else raw_qty
            items.append(
                ExtractedItem(
                    description=f"{label} social media {'post' if qty == 1 else 'posts'}",
                    quantity=qty,
                    sku_match=None,
                    in_scope=True,
                    clause_ref=in_scope_ref,
                )
            )

        # Podcast editing / RSS setup (unlisted -> manual pricing).
        if "podcast" in lower:
            description = (
                "Podcast episode edit and RSS setup" if "rss" in lower else "Podcast editing"
            )
            items.append(
                ExtractedItem(
                    description=description,
                    quantity=1,
                    sku_match=None,
                    in_scope=False,
                    clause_ref=general_out_ref,
                )
            )

        if not items:
            fallback = email.subject.strip() or "Unspecified request"
            items.append(
                ExtractedItem(
                    description=fallback[:300],
                    quantity=1,
                    sku_match=None,
                    in_scope=False,
                    clause_ref=general_out_ref,
                )
            )

        summary = " + ".join(item.description for item in items)[:500]
        return ExtractionResult(
            summary=summary,
            requested_deadline=_parse_deadline(body, email, contract),
            items=items,
            notes="Deterministic demo extractor (LLM_MODEL not configured).",
        )


# ---------------------------------------------------------------------------
# Pydantic AI extractor (real LLM)
# ---------------------------------------------------------------------------
EXTRACTION_INSTRUCTIONS = """\
You extract scope-request details from a client email for an agency owner.
You NEVER compute prices, totals, or fees. You only read and extract.

Return:
- summary: one short phrase naming what the client is asking for.
- requested_deadline: an ISO 8601 timestamp with timezone if the email states a concrete
  deadline (convert to UTC); null if no concrete date/time is stated. Never guess.
- items: each distinct requested item with:
  - description: short human label from the email (do not invent brand names);
  - quantity: integer from the email, default 1;
  - sku_match: ONLY a SKU from the provided rate card if the item clearly matches it, else null;
  - in_scope: true ONLY if the item is expressly covered by an in_scope clause; then
    clause_ref must be that clause's ref;
  - clause_ref: ref of the most relevant provided contract clause, or null.
- notes: optional caveats (ambiguities), never prices.

Rules:
- Use ONLY SKUs and clause refs that appear in the provided list. Never invent SKUs or refs.
- An item that is not clearly on the rate card and not clearly in scope must have
  sku_match = null, in_scope = false (the system will flag it for manual pricing).
- Ignore signatures, greetings, and small talk.
"""


def build_extraction_prompt(
    email: InboundEmail,
    *,
    contract: ContractPolicy,
    clauses: list[Clause],
    rate_card: list[RateCardItem],
) -> str:
    clause_lines = "\n".join(
        f"- [{c.ref}] ({c.category}) {c.heading}: {c.body}"
        for c in sorted(clauses, key=lambda c: c.sort_order)
    )
    # Deliberately no prices in the prompt: the LLM matches names to SKUs only.
    rate_lines = "\n".join(
        f"- SKU {r.sku}: {r.name} ({r.unit}) - {r.description or ''}" for r in rate_card if r.active
    )
    return f"""\
CONTRACT: {contract.title}
Client signatory: {contract.signatory_name} <{contract.signatory_email}>
Business hours: {contract.business_hours_start.strftime("%H:%M")}-{contract.business_hours_end.strftime("%H:%M")} {contract.timezone}, Mon-Fri
Rush rule: requests under {contract.rush_threshold_business_hours} business hours incur a rush fee.

CONTRACT CLAUSES:
{clause_lines}

RATE CARD (names only):
{rate_lines}

EMAIL:
From: {email.from_name or ""} <{email.from_email}>
Received: {email.received_at.isoformat()}
Subject: {email.subject}

{email.body_text}
"""


class PydanticAIExtractor:
    """Read-only extraction through a Pydantic AI v2 Agent."""

    def __init__(
        self,
        model: str | Model,
        *,
        max_output_tokens: int = 1500,
        spend_guard: SpendGuard | None = None,
    ) -> None:
        self._model_name = model if isinstance(model, str) else type(model).__name__
        self._agent: Agent[None, ExtractionResult] = Agent(
            model,
            output_type=ExtractionResult,
            instructions=EXTRACTION_INSTRUCTIONS,
            retries=2,
        )
        self._max_output_tokens = max_output_tokens
        self._spend_guard = spend_guard

    def extract(
        self,
        email: InboundEmail,
        *,
        contract: ContractPolicy,
        clauses: list[Clause],
        rate_card: list[RateCardItem],
    ) -> ExtractionResult:
        prompt = build_extraction_prompt(
            email, contract=contract, clauses=clauses, rate_card=rate_card
        )
        cost_limit: Decimal | None = None
        if self._spend_guard is not None:
            remaining = self._spend_guard.remaining_budget_usd()
            if remaining <= 0:
                raise SpendCapExceeded("daily LLM spend cap reached; no extraction call was made")
            cost_limit = remaining
        try:
            result = self._agent.run_sync(
                prompt,
                usage_limits=UsageLimits(request_limit=1, cost_limit=cost_limit),
            )
        except Exception as exc:  # noqa: BLE001 - normalize provider errors for the pipeline
            raise ExtractionError(f"LLM extraction failed: {type(exc).__name__}: {exc}") from exc

        usage = result.usage
        if self._spend_guard is not None:
            self._spend_guard.record(model=self._model_name, usage=usage)
        return result.output


def create_extractor(settings: Settings, *, spend_guard: SpendGuard | None = None) -> Extractor:
    if settings.use_llm and settings.llm_model:
        return PydanticAIExtractor(
            settings.llm_model,
            max_output_tokens=settings.llm_max_output_tokens,
            spend_guard=spend_guard,
        )
    return StubExtractor()
