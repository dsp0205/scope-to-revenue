"""Pydantic domain models and API DTOs."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, field_validator, model_validator

from .sanitize import sanitize_json, sanitize_text

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Human-entered prices are integer cents. Cap them well below bigint overflow so a
# typo or malicious payload cannot blow up totals or line math.
MAX_MANUAL_UNIT_PRICE_CENTS = 1_000_000_000  # $10,000,000.00
MAX_LINE_TOTAL_CENTS = 1_000_000_000

ClauseCategory = Literal["in_scope", "out_of_scope", "not_included", "process"]
PricingStatus = Literal["included", "priced", "manual_priced", "manual_pricing_required"]
Decision = Literal["quote", "absorb", "park"]
RequestStatus = Literal[
    "pending_analysis",
    "pending_decision",
    "draft_staged",
    "awaiting_client",
    "client_approved",
    "client_declined",
    "closed",
]
LedgerCategory = Literal[
    "revenue_at_risk", "quoted", "approved", "absorbed_goodwill", "parked", "declined"
]


def _to_utc(value: datetime) -> datetime:
    """Normalize to an aware UTC datetime; naive values are treated as UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class _OrmModel(BaseModel):
    model_config = {"from_attributes": True}


# ---------------------------------------------------------------------------
# Database row models
# ---------------------------------------------------------------------------
class Client(_OrmModel):
    id: UUID
    slug: str
    name: str
    primary_contact_name: str
    primary_contact_email: str
    billing_email: str | None = None
    is_demo: bool = False


class ContractPolicy(_OrmModel):
    id: UUID
    client_id: UUID
    title: str
    status: str
    signed_on: date
    signatory_name: str
    signatory_email: str
    timezone: str
    business_hours_start: time
    business_hours_end: time
    rush_threshold_business_hours: int
    rush_fee_bps: int


class Clause(_OrmModel):
    id: UUID
    contract_id: UUID
    ref: str
    heading: str
    body: str
    category: ClauseCategory
    sort_order: int = 0


class RateCardItem(_OrmModel):
    id: UUID
    sku: str
    name: str
    description: str | None = None
    unit: str = "each"
    unit_price_cents: int
    currency: str = "USD"
    rush_eligible: bool = True
    active: bool = True


# ---------------------------------------------------------------------------
# Extraction (LLM or deterministic demo stub produces ONLY this)
# ---------------------------------------------------------------------------
class ExtractedItem(BaseModel):
    description: str = Field(min_length=1, max_length=300)
    quantity: int = Field(default=1, ge=1, le=100)
    sku_match: str | None = Field(default=None, max_length=64)
    in_scope: bool = False
    clause_ref: str | None = Field(default=None, max_length=32)

    @model_validator(mode="before")
    @classmethod
    def _sanitize_item(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {
            key: sanitize_text(value) if isinstance(value, str) else value
            for key, value in data.items()
        }


class ExtractionResult(BaseModel):
    summary: str = Field(default="", max_length=500)
    requested_deadline: datetime | None = None
    items: list[ExtractedItem] = Field(default_factory=list, max_length=30)
    notes: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="before")
    @classmethod
    def _sanitize_result(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {
            key: sanitize_text(value) if isinstance(value, str) else value
            for key, value in data.items()
        }

    @field_validator("requested_deadline")
    @classmethod
    def _deadline_utc(cls, value: datetime | None) -> datetime | None:
        # Naive deadlines are interpreted in the contract timezone later; mark them
        # for that treatment by leaving tzinfo as None. Aware values become UTC.
        if value is None or value.tzinfo is None:
            return value
        return value.astimezone(UTC)


class PricingLine(BaseModel):
    line_no: int
    sku: str | None = None
    description: str
    quantity: int
    unit_price_cents: int | None = None
    line_total_cents: int | None = None
    pricing_status: PricingStatus
    in_scope: bool
    clause_ref: str | None = None
    rush_eligible: bool = False


class AuditResult(BaseModel):
    items: list[PricingLine]
    subtotal_cents: int
    rush_fee_cents: int
    total_cents: int
    rush_applied: bool
    business_seconds_to_deadline: int | None
    has_manual_items: bool
    sender_mismatch: bool
    sender_mismatch_detail: str | None
    requested_deadline: datetime | None
    clause_refs: list[str]
    summary: str


# ---------------------------------------------------------------------------
# Inbound email
# ---------------------------------------------------------------------------
class InboundEmail(BaseModel):
    rfc_message_id: str = Field(min_length=3, max_length=998)
    from_email: str = Field(max_length=320)
    from_name: str | None = Field(default=None, max_length=200)
    to_email: str = Field(max_length=320)
    subject: str = Field(default="", max_length=500)
    body_text: str = Field(min_length=1, max_length=100_000)
    received_at: datetime
    provider: Literal["console", "agentmail", "resend"] = "console"
    provider_message_id: str | None = None
    raw_payload: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _sanitize_inbound(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        cleaned = dict(data)
        for key in ("rfc_message_id", "from_name", "subject", "body_text", "provider_message_id"):
            value = cleaned.get(key)
            if isinstance(value, str):
                cleaned[key] = sanitize_text(value)
        if isinstance(cleaned.get("raw_payload"), dict):
            cleaned["raw_payload"] = sanitize_json(cleaned["raw_payload"])
        return cleaned

    @field_validator("rfc_message_id")
    @classmethod
    def _clean_message_id(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("rfc_message_id must not be blank")
        return cleaned

    @field_validator("from_email", "to_email")
    @classmethod
    def _valid_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_RE.match(cleaned):
            raise ValueError(f"invalid email address: {value!r}")
        return cleaned

    @field_validator("received_at")
    @classmethod
    def _received_utc(cls, value: datetime) -> datetime:
        return _to_utc(value)


# ---------------------------------------------------------------------------
# API views
# ---------------------------------------------------------------------------
class RequestItemView(BaseModel):
    id: UUID
    line_no: int
    sku: str | None
    description: str
    quantity: int
    unit_price_cents: int | None
    line_total_cents: int | None
    pricing_status: PricingStatus
    in_scope: bool
    clause_ref: str | None


class ClauseCitation(BaseModel):
    ref: str
    heading: str
    category: ClauseCategory
    body: str


class ScopeRequestView(BaseModel):
    id: UUID
    client_id: UUID
    client_name: str
    client_slug: str
    is_demo: bool
    contract_id: UUID
    contract_title: str
    status: RequestStatus
    requested_deadline: datetime | None
    sender_mismatch: bool
    sender_mismatch_detail: str | None
    summary: str | None
    has_manual_items: bool
    subtotal_cents: int
    rush_fee_cents: int
    rush_applied: bool
    total_cents: int
    currency: str
    decision: Decision | None
    decided_by: str | None
    decided_at: datetime | None
    draft_subject: str | None
    draft_body: str | None
    draft_provider_id: str | None
    draft_staged_at: datetime | None
    reminder_due_at: datetime | None
    reminder_sent_at: datetime | None
    workflow_id: str | None
    created_at: datetime
    updated_at: datetime
    items: list[RequestItemView] = Field(default_factory=list)
    clauses_cited: list[ClauseCitation] = Field(default_factory=list)
    email_subject: str
    email_from: str
    email_from_name: str | None
    email_body: str
    email_received_at: datetime


class DecisionInput(BaseModel):
    decision: Decision
    actor: str | None = Field(default=None, max_length=200)
    # item_id (uuid string) -> unit price in integer cents. Required for requests
    # that still have manual_pricing_required items.
    manual_prices: dict[str, int] = Field(default_factory=dict)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("manual_prices", mode="before")
    @classmethod
    def _validate_manual_prices(cls, value: Any) -> dict[str, int]:
        if value is None:
            return {}
        if not isinstance(value, dict):
            raise ValueError("manual_prices must be an object mapping item ids to cents")
        for item_id, cents in value.items():
            # bool is a subclass of int; never accept True/False as a price.
            if isinstance(cents, bool) or not isinstance(cents, int):
                raise ValueError(f"manual price for {item_id} must be an integer number of cents")
            if cents < 0:
                raise ValueError(f"manual price for {item_id} must be >= 0 cents")
            if cents > MAX_MANUAL_UNIT_PRICE_CENTS:
                raise ValueError(f"manual price for {item_id} exceeds the maximum allowed")
        return value

    @field_validator("note")
    @classmethod
    def _sanitize_note(cls, value: str | None) -> str | None:
        return sanitize_text(value) if isinstance(value, str) else value


class RevenueSummaryView(BaseModel):
    currency: str = "USD"
    revenue_protected_cents: int = 0
    quoted_cents: int = 0
    approved_cents: int = 0
    absorbed_goodwill_cents: int = 0
    parked_cents: int = 0
    declined_cents: int = 0
    protected_request_count: int = 0


class RevenueEventView(BaseModel):
    id: UUID
    entry_no: int
    client_name: str
    scope_request_id: UUID
    event_type: str
    category: str | None
    list_value_cents: int
    quoted_cents: int
    rush_fee_cents: int
    currency: str
    actor: str | None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class RevenueTrackerView(BaseModel):
    summary: RevenueSummaryView
    events: list[RevenueEventView] = Field(default_factory=list)


class ScenarioSummary(BaseModel):
    id: str
    label: str
    description: str


class ScenarioRunInput(BaseModel):
    scenario_id: str = Field(min_length=1, max_length=64)


class PlaygroundCustomEmailInput(BaseModel):
    from_name: str | None = Field(default=None, max_length=200)
    from_email: str = Field(min_length=3, max_length=320)
    subject: str = Field(default="", max_length=500)
    body_text: str = Field(min_length=1, max_length=20_000)

    @field_validator("from_email")
    @classmethod
    def _valid_from_email(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if not EMAIL_RE.match(cleaned):
            raise ValueError(f"invalid email address: {value!r}")
        return cleaned


class PlaygroundRunInput(BaseModel):
    scenario_id: str | None = Field(default=None, max_length=64)
    email: PlaygroundCustomEmailInput | None = None

    @model_validator(mode="after")
    def _exactly_one_source(self) -> PlaygroundRunInput:
        if (self.scenario_id is None) == (self.email is None):
            raise ValueError("provide exactly one of scenario_id or email")
        return self


class ClientResponseInput(BaseModel):
    response: Literal["approved", "declined"]


class ReminderDispatchResult(BaseModel):
    reminded: int
    request_ids: list[UUID] = Field(default_factory=list)


class ScenarioRunResult(BaseModel):
    run_id: str
    scenario_id: str
    request: ScopeRequestView
    steps: list[str]


class DecisionResult(BaseModel):
    request: ScopeRequestView
    revenue: RevenueSummaryView


class IngestResult(BaseModel):
    status: Literal[
        "accepted", "ignored", "duplicate", "error", "client_approved", "client_declined"
    ]
    reason: str | None = None
    inbound_email_id: UUID | None = None
    request: ScopeRequestView | None = None
    trace: list[str] = Field(default_factory=list)


class ReminderResult(BaseModel):
    request_id: UUID
    reminded: bool
    reminder_sent_at: datetime | None = None
    reason: str | None = None


class ApiResponse[T](BaseModel):
    """Consistent response envelope for every API route."""

    success: bool = True
    data: T | None = None
    error: str | None = None
    meta: dict[str, Any] | None = None
