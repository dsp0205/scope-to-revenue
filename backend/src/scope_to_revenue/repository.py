"""Postgres persistence for Scope-to-Revenue (psycopg 3).

Every write that spans tables runs in one transaction. Email dedupe uses
``INSERT ... ON CONFLICT (rfc_message_id) DO NOTHING`` and is always executed
before any extraction/AI call.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .config import Settings
from .drafts import render_decision_draft, render_follow_up_draft
from .errors import (
    ConflictError,
    InvalidInputError,
    ManualPricingRequiredError,
    NotFoundError,
)
from .pricing import reprice_lines
from .sanitize import sanitize_json, sanitize_text
from .schemas import (
    MAX_LINE_TOTAL_CENTS,
    MAX_MANUAL_UNIT_PRICE_CENTS,
    AuditResult,
    Clause,
    ClauseCitation,
    Client,
    ContractPolicy,
    Decision,
    ExtractionResult,
    InboundEmail,
    PricingLine,
    RateCardItem,
    RequestItemView,
    RevenueEventView,
    RevenueSummaryView,
    RevenueTrackerView,
    ScopeRequestView,
)

DECIDABLE_STATUSES = frozenset({"pending_decision", "draft_staged"})
CLIENT_REPLY_STATUSES = frozenset({"draft_staged", "awaiting_client"})


@dataclass(frozen=True)
class ClientContext:
    """Everything pricing/audit needs for one client's active contract."""

    client: Client
    contract: ContractPolicy
    clauses: list[Clause]
    rate_card: list[RateCardItem]


@dataclass(frozen=True)
class InsertEmailOutcome:
    inbound_email_id: UUID
    inserted: bool
    filter_status: str | None = None
    existing_request_id: UUID | None = None


@dataclass(frozen=True)
class DecisionOutcome:
    request: ScopeRequestView
    reminder_due_at: datetime | None


@dataclass(frozen=True)
class ReminderOutcome:
    reminded: bool
    request: ScopeRequestView | None
    reminder_sent_at: datetime | None = None
    reason: str | None = None


class Repository:
    def __init__(self, database_url: str) -> None:
        if not database_url:
            raise ValueError("DATABASE_URL is required")
        self._url = database_url

    @contextmanager
    def _tx(self) -> Iterator[psycopg.Cursor[dict[str, Any]]]:
        with psycopg.connect(self._url, row_factory=dict_row) as conn:
            with conn.cursor() as cur:
                yield cur
            conn.commit()

    # ------------------------------------------------------------------
    # Clients, contracts, clauses, rate card
    # ------------------------------------------------------------------
    def _context_for_client_id(
        self, cur: psycopg.Cursor[dict[str, Any]], client_id: UUID
    ) -> ClientContext | None:
        cur.execute("select * from public.clients where id = %s", (client_id,))
        client_row = cur.fetchone()
        if client_row is None:
            return None
        cur.execute(
            """
            select * from public.contracts
            where client_id = %s and status = 'active'
            order by signed_on desc, created_at desc
            limit 1
            """,
            (client_id,),
        )
        contract_row = cur.fetchone()
        if contract_row is None:
            return None
        cur.execute(
            "select * from public.contract_clauses where contract_id = %s order by sort_order, ref",
            (contract_row["id"],),
        )
        clauses = [Clause.model_validate(row) for row in cur.fetchall()]
        cur.execute("select * from public.rate_card_items where active order by sku")
        rate_card = [RateCardItem.model_validate(row) for row in cur.fetchall()]
        return ClientContext(
            client=Client.model_validate(client_row),
            contract=ContractPolicy.model_validate(contract_row),
            clauses=clauses,
            rate_card=rate_card,
        )

    def get_context_by_slug(self, slug: str) -> ClientContext | None:
        with self._tx() as cur:
            cur.execute("select id from public.clients where slug = %s", (slug,))
            row = cur.fetchone()
            if row is None:
                return None
            return self._context_for_client_id(cur, row["id"])

    def resolve_context_for_sender(
        self, sender_email: str, *, prefer_demo_slug: str | None = None
    ) -> ClientContext:
        """Route an inbound sender to a client context.

        * ``prefer_demo_slug`` forces the public-playground demo client.
        * Otherwise the sender is matched against each active contract's
          signatory and the client's primary contact. Unknown senders fall back
          to the demo client so the audit flags a sender mismatch instead of
          silently dropping the message.
        """
        with self._tx() as cur:
            if prefer_demo_slug:
                cur.execute("select id from public.clients where slug = %s", (prefer_demo_slug,))
                row = cur.fetchone()
                if row is None:
                    raise NotFoundError(f"demo client {prefer_demo_slug!r} is not seeded")
                context = self._context_for_client_id(cur, row["id"])
                if context is None:
                    raise NotFoundError(f"demo client {prefer_demo_slug!r} has no active contract")
                return context

            normalized = sender_email.strip().lower()
            cur.execute(
                """
                select c.id
                from public.clients c
                join public.contracts ct
                  on ct.client_id = c.id and ct.status = 'active'
                where lower(c.primary_contact_email) = %s
                   or lower(ct.signatory_email) = %s
                order by (lower(ct.signatory_email) = %s) desc, c.is_demo desc
                limit 1
                """,
                (normalized, normalized, normalized),
            )
            row = cur.fetchone()
            if row is not None:
                context = self._context_for_client_id(cur, row["id"])
                if context is not None:
                    return context

            cur.execute(
                """
                select c.id
                from public.clients c
                join public.contracts ct
                  on ct.client_id = c.id and ct.status = 'active'
                where c.is_demo = true
                order by c.created_at
                limit 1
                """
            )
            row = cur.fetchone()
            if row is None:
                raise NotFoundError("no client context found for sender")
            context = self._context_for_client_id(cur, row["id"])
            if context is None:
                raise NotFoundError("demo client has no active contract")
            return context

    def ping(self) -> bool:
        with self._tx() as cur:
            cur.execute("select 1 as ok")
            row = cur.fetchone()
        return bool(row and row["ok"] == 1)

    def reset_demo_requests(self) -> int:
        """Delete demo-client requests, items, ledger rows, and orphaned inbound emails.

        Seed data (client, contract, clauses, rate card) is untouched. Ledger
        rows are deleted first because they restrict request deletion.
        """
        with self._tx() as cur:
            cur.execute("select id from public.clients where is_demo = true")
            demo_ids = [row["id"] for row in cur.fetchall()]
            if not demo_ids:
                return 0
            cur.execute("delete from public.revenue_log where client_id = any(%s)", (demo_ids,))
            cur.execute(
                "delete from public.scope_requests where client_id = any(%s) returning id",
                (demo_ids,),
            )
            deleted = len(cur.fetchall())
            cur.execute(
                """
                delete from public.inbound_emails e
                where not exists (
                  select 1 from public.scope_requests r where r.inbound_email_id = e.id
                )
                """
            )
        return deleted

    def get_clauses_for_contract(self, contract_id: UUID) -> list[Clause]:
        with self._tx() as cur:
            cur.execute(
                "select * from public.contract_clauses where contract_id = %s order by sort_order, ref",
                (contract_id,),
            )
            return [Clause.model_validate(row) for row in cur.fetchall()]

    # ------------------------------------------------------------------
    # Inbound emails (idempotency guard)
    # ------------------------------------------------------------------
    def insert_inbound_email(self, email: InboundEmail) -> InsertEmailOutcome:
        """Insert an inbound email, deduplicating on the RFC Message-ID.

        Returns ``inserted=False`` when the Message-ID already exists; callers
        MUST stop before any extraction/AI call in that case.
        """
        provider_payload = sanitize_json(email.raw_payload or {})
        with self._tx() as cur:
            cur.execute(
                """
                insert into public.inbound_emails (
                  provider, provider_message_id, rfc_message_id, from_email, from_name,
                  to_email, subject, body_text, received_at, raw_payload
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                on conflict (rfc_message_id) do nothing
                returning id
                """,
                (
                    email.provider,
                    sanitize_text(email.provider_message_id)
                    if email.provider_message_id
                    else None,
                    email.rfc_message_id,
                    email.from_email,
                    sanitize_text(email.from_name) if email.from_name else None,
                    email.to_email,
                    sanitize_text(email.subject),
                    sanitize_text(email.body_text),
                    email.received_at,
                    Jsonb(provider_payload),
                ),
            )
            row = cur.fetchone()
            if row is not None:
                return InsertEmailOutcome(inbound_email_id=row["id"], inserted=True)

            cur.execute(
                """
                select e.id, e.filter_status, r.id as request_id
                from public.inbound_emails e
                left join public.scope_requests r on r.inbound_email_id = e.id
                where e.rfc_message_id = %s
                """,
                (email.rfc_message_id,),
            )
            existing = cur.fetchone()
            if existing is None:
                raise ConflictError("inbound email conflicted on another unique key")
            return InsertEmailOutcome(
                inbound_email_id=existing["id"],
                inserted=False,
                filter_status=existing["filter_status"],
                existing_request_id=existing["request_id"],
            )

    def mark_inbound_email(self, inbound_email_id: UUID, status: str, reason: str | None) -> None:
        if status not in {"pending", "accepted", "ignored", "error"}:
            raise ValueError(f"invalid inbound email status: {status}")
        with self._tx() as cur:
            cur.execute(
                "update public.inbound_emails set filter_status = %s, filter_reason = %s where id = %s",
                (status, reason, inbound_email_id),
            )

    # ------------------------------------------------------------------
    # Audit persistence
    # ------------------------------------------------------------------
    def create_audited_request(
        self,
        *,
        inbound_email_id: UUID,
        email_received_at: datetime,
        context: ClientContext,
        extraction: ExtractionResult,
        audit: AuditResult,
    ) -> UUID:
        del email_received_at  # stored on inbound_emails; kept for call-site clarity
        request_id = UUID(int=0)
        with self._tx() as cur:
            cur.execute(
                """
                insert into public.scope_requests (
                  client_id, contract_id, inbound_email_id, status, requested_deadline,
                  sender_mismatch, sender_mismatch_detail, extraction, has_manual_items,
                  subtotal_cents, rush_fee_cents, total_cents, currency, rush_applied
                ) values (%s, %s, %s, 'pending_decision', %s, %s, %s, %s, %s, %s, %s, %s, 'USD', %s)
                returning id
                """,
                (
                    context.client.id,
                    context.contract.id,
                    inbound_email_id,
                    audit.requested_deadline,
                    audit.sender_mismatch,
                    audit.sender_mismatch_detail,
                    Jsonb(extraction.model_dump(mode="json")),
                    audit.has_manual_items,
                    audit.subtotal_cents,
                    audit.rush_fee_cents,
                    audit.total_cents,
                    audit.rush_applied,
                ),
            )
            row = cur.fetchone()
            if row is None:  # pragma: no cover - insert always returns a row
                raise RuntimeError("scope request insert returned no id")
            request_id = row["id"]

            for line in audit.items:
                cur.execute(
                    """
                    insert into public.scope_request_items (
                      scope_request_id, line_no, sku, description, quantity,
                      unit_price_cents, line_total_cents, pricing_status, in_scope, clause_ref
                    ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        request_id,
                        line.line_no,
                        line.sku,
                        line.description,
                        line.quantity,
                        line.unit_price_cents,
                        line.line_total_cents,
                        line.pricing_status,
                        line.in_scope,
                        line.clause_ref,
                    ),
                )

            cur.execute(
                """
                insert into public.revenue_log (
                  client_id, scope_request_id, event_type, category,
                  list_value_cents, quoted_cents, rush_fee_cents, currency, metadata
                ) values (%s, %s, 'request_audited', 'revenue_at_risk', %s, 0, %s, 'USD', %s)
                """,
                (
                    context.client.id,
                    request_id,
                    audit.total_cents,
                    audit.rush_fee_cents,
                    Jsonb({"has_manual_items": audit.has_manual_items}),
                ),
            )
            cur.execute(
                "update public.inbound_emails set filter_status = 'accepted', filter_reason = null where id = %s",
                (inbound_email_id,),
            )
        return request_id

    # ------------------------------------------------------------------
    # Request views
    # ------------------------------------------------------------------
    _REQUEST_SELECT = """
        select
          r.*,
          (r.extraction->>'summary') as summary,
          c.name as client_name,
          c.slug as client_slug,
          c.is_demo as is_demo,
          c.primary_contact_name as client_contact_name,
          c.primary_contact_email as client_contact_email,
          ct.title as contract_title,
          ct.timezone as contract_timezone,
          ct.rush_fee_bps as contract_rush_fee_bps,
          ct.rush_threshold_business_hours as contract_rush_threshold_hours,
          e.subject as email_subject,
          e.from_email as email_from,
          e.from_name as email_from_name,
          e.body_text as email_body,
          e.received_at as email_received_at
        from public.scope_requests r
        join public.clients c on c.id = r.client_id
        join public.contracts ct on ct.id = r.contract_id
        join public.inbound_emails e on e.id = r.inbound_email_id
    """

    def _hydrate_requests(
        self, cur: psycopg.Cursor[dict[str, Any]], rows: list[dict[str, Any]]
    ) -> list[ScopeRequestView]:
        if not rows:
            return []
        request_ids = [row["id"] for row in rows]
        cur.execute(
            """
            select * from public.scope_request_items
            where scope_request_id = any(%s)
            order by scope_request_id, line_no
            """,
            (request_ids,),
        )
        items_by_request: dict[UUID, list[RequestItemView]] = {}
        refs_by_request: dict[UUID, set[str]] = {}
        contract_by_request = {row["id"]: row["contract_id"] for row in rows}
        contract_refs: dict[UUID, set[str]] = {}
        for item_row in cur.fetchall():
            request_id = item_row["scope_request_id"]
            items_by_request.setdefault(request_id, []).append(
                RequestItemView.model_validate(item_row)
            )
            ref = item_row["clause_ref"]
            if ref:
                refs_by_request.setdefault(request_id, set()).add(ref)
                contract_refs.setdefault(contract_by_request[request_id], set()).add(ref)

        clauses_by_contract: dict[UUID, dict[str, ClauseCitation]] = {}
        if contract_refs:
            cur.execute(
                """
                select * from public.contract_clauses
                where contract_id = any(%s)
                order by sort_order, ref
                """,
                (list(contract_refs.keys()),),
            )
            for clause_row in cur.fetchall():
                clause = Clause.model_validate(clause_row)
                clauses_by_contract.setdefault(clause.contract_id, {})[clause.ref] = ClauseCitation(
                    ref=clause.ref,
                    heading=clause.heading,
                    category=clause.category,
                    body=clause.body,
                )

        views: list[ScopeRequestView] = []
        for row in rows:
            refs = refs_by_request.get(row["id"], set())
            clause_map = clauses_by_contract.get(row["contract_id"], {})
            clauses_cited = [clause_map[ref] for ref in sorted(refs) if ref in clause_map]
            view_fields = {
                key: row[key]
                for key in (
                    "id",
                    "client_id",
                    "client_name",
                    "client_slug",
                    "is_demo",
                    "contract_id",
                    "contract_title",
                    "status",
                    "requested_deadline",
                    "sender_mismatch",
                    "sender_mismatch_detail",
                    "summary",
                    "has_manual_items",
                    "subtotal_cents",
                    "rush_fee_cents",
                    "rush_applied",
                    "total_cents",
                    "currency",
                    "decision",
                    "decided_by",
                    "decided_at",
                    "draft_subject",
                    "draft_body",
                    "draft_provider_id",
                    "draft_staged_at",
                    "reminder_due_at",
                    "reminder_sent_at",
                    "workflow_id",
                    "created_at",
                    "updated_at",
                    "email_subject",
                    "email_from",
                    "email_from_name",
                    "email_body",
                    "email_received_at",
                )
            }
            views.append(
                ScopeRequestView(
                    **view_fields,
                    items=items_by_request.get(row["id"], []),
                    clauses_cited=clauses_cited,
                )
            )
        return views

    def get_request_view(self, request_id: UUID) -> ScopeRequestView | None:
        with self._tx() as cur:
            cur.execute(self._REQUEST_SELECT + " where r.id = %s", (request_id,))
            row = cur.fetchone()
            if row is None:
                return None
            return self._hydrate_requests(cur, [row])[0]

    def list_request_views(
        self,
        *,
        status: str | None = None,
        statuses: tuple[str, ...] | None = None,
        demo_only: bool = False,
        limit: int = 100,
    ) -> list[ScopeRequestView]:
        limit = max(1, min(limit, 200))
        clauses: list[str] = []
        params: list[Any] = []
        if status:
            clauses.append("r.status = %s")
            params.append(status)
        elif statuses:
            clauses.append("r.status = any(%s)")
            params.append(list(statuses))
        if demo_only:
            clauses.append("c.is_demo = true")
        where = f" where {' and '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._tx() as cur:
            cur.execute(
                self._REQUEST_SELECT + where + " order by r.created_at desc, r.id desc limit %s",
                params,
            )
            rows = cur.fetchall()
            return self._hydrate_requests(cur, rows)

    # ------------------------------------------------------------------
    # Owner decision + draft staging
    # ------------------------------------------------------------------
    def set_workflow_id(self, request_id: UUID, workflow_id: str | None) -> None:
        with self._tx() as cur:
            cur.execute(
                "update public.scope_requests set workflow_id = %s where id = %s",
                (workflow_id, request_id),
            )

    def stage_decision(
        self,
        request_id: UUID,
        *,
        decision: Decision,
        actor: str,
        manual_prices: dict[str, int] | None = None,
        note: str | None = None,
        agency_name: str = "Scope & Ledger Studio",
        reminder_delay_seconds: int = 48 * 3600,
    ) -> DecisionOutcome:
        """Apply the owner's decision, price any manual items, stage a draft.

        Never sends email: only stores the draft. Logs the full list value for
        every decision, including Goodwill and Park.
        """
        manual_prices = manual_prices or {}
        for item_id, cents in manual_prices.items():
            if (
                not isinstance(cents, int)
                or isinstance(cents, bool)
                or cents < 0
                or cents > MAX_MANUAL_UNIT_PRICE_CENTS
            ):
                raise InvalidInputError(
                    f"manual price for {item_id} must be an integer in cents within the allowed range"
                )

        with self._tx() as cur:
            cur.execute(
                "select * from public.scope_requests where id = %s for update", (request_id,)
            )
            req = cur.fetchone()
            if req is None:
                raise NotFoundError("scope request not found")
            if req["status"] not in DECIDABLE_STATUSES:
                raise ConflictError(
                    f"request in status {req['status']!r} cannot be decided; "
                    "client responses are final"
                )

            cur.execute("select * from public.clients where id = %s", (req["client_id"],))
            client = Client.model_validate(cur.fetchone())
            cur.execute("select * from public.contracts where id = %s", (req["contract_id"],))
            contract = ContractPolicy.model_validate(cur.fetchone())

            cur.execute(
                """
                select i.*, coalesce(rc.rush_eligible, false) as rush_eligible
                from public.scope_request_items i
                left join public.rate_card_items rc on rc.sku = i.sku
                where i.scope_request_id = %s
                order by i.line_no
                """,
                (request_id,),
            )
            rows = cur.fetchall()
            if not rows:
                raise ConflictError("scope request has no priced line items to decide")

            manual_items = [
                row for row in rows if row["pricing_status"] == "manual_pricing_required"
            ]
            manual_item_ids = {str(row["id"]) for row in manual_items}
            unknown_ids = sorted(set(manual_prices) - manual_item_ids)
            if unknown_ids:
                raise InvalidInputError(
                    f"manual_prices given for non-manual item(s): {', '.join(unknown_ids)}"
                )
            missing = sorted(manual_item_ids - set(manual_prices))
            if missing:
                raise ManualPricingRequiredError(missing)

            for row in manual_items:
                unit_price = manual_prices[str(row["id"])]
                line_total = row["quantity"] * unit_price
                if line_total > MAX_LINE_TOTAL_CENTS:
                    raise InvalidInputError(
                        f"line total for item {row['id']} exceeds the allowed maximum"
                    )
                cur.execute(
                    """
                    update public.scope_request_items
                    set pricing_status = 'manual_priced',
                        unit_price_cents = %s,
                        line_total_cents = %s
                    where id = %s
                    """,
                    (unit_price, line_total, row["id"]),
                )
                row["pricing_status"] = "manual_priced"
                row["unit_price_cents"] = unit_price
                row["line_total_cents"] = line_total

            lines = [
                PricingLine(
                    line_no=row["line_no"],
                    sku=row["sku"],
                    description=row["description"],
                    quantity=row["quantity"],
                    unit_price_cents=row["unit_price_cents"],
                    line_total_cents=row["line_total_cents"],
                    pricing_status=row["pricing_status"],
                    in_scope=row["in_scope"],
                    clause_ref=row["clause_ref"],
                    rush_eligible=bool(row["rush_eligible"]),
                )
                for row in rows
            ]
            subtotal_cents, rush_fee_cents, total_cents = reprice_lines(
                lines, contract=contract, rush_applied=bool(req["rush_applied"])
            )

            report_deadline = (
                req["requested_deadline"].astimezone(ZoneInfo(contract.timezone))
                if req["requested_deadline"] is not None
                else None
            )
            draft = render_decision_draft(
                decision=decision,
                client_name=client.name,
                contact_name=client.primary_contact_name,
                contract_title=contract.title,
                summary=req["extraction"].get("summary", "") if req["extraction"] else "",
                items=lines,
                subtotal_cents=subtotal_cents,
                rush_fee_cents=rush_fee_cents,
                total_cents=total_cents,
                rush_applied=bool(req["rush_applied"]),
                rush_fee_bps=contract.rush_fee_bps,
                rush_threshold_business_hours=contract.rush_threshold_business_hours,
                requested_deadline=report_deadline,
                agency_name=agency_name,
                currency=req["currency"],
            )

            now = datetime.now(UTC)
            reminder_due_at = (
                now + timedelta(seconds=reminder_delay_seconds) if decision == "quote" else None
            )
            has_manual_left = any(
                row["pricing_status"] == "manual_pricing_required" for row in rows
            )

            cur.execute(
                """
                update public.scope_requests
                set status = 'draft_staged',
                    decision = %s,
                    decided_by = %s,
                    decided_at = %s,
                    subtotal_cents = %s,
                    rush_fee_cents = %s,
                    total_cents = %s,
                    has_manual_items = %s,
                    draft_subject = %s,
                    draft_body = %s,
                    draft_provider_id = null,
                    draft_staged_at = %s,
                    reminder_due_at = %s,
                    reminder_sent_at = null,
                    workflow_id = null
                where id = %s
                """,
                (
                    decision,
                    actor,
                    now,
                    subtotal_cents,
                    rush_fee_cents,
                    total_cents,
                    has_manual_left,
                    draft.subject,
                    draft.body,
                    now,
                    reminder_due_at,
                    request_id,
                ),
            )

            if decision == "quote":
                event_type, category = "decision_quote", "quoted"
                quoted_cents = total_cents
            elif decision == "absorb":
                event_type, category = "decision_absorb", "absorbed_goodwill"
                quoted_cents = 0
            else:
                event_type, category = "decision_park", "parked"
                quoted_cents = 0
            metadata: dict[str, Any] = {}
            cleaned_note = sanitize_text(note).strip() if note else ""
            if cleaned_note:
                metadata["note"] = cleaned_note
            if manual_prices:
                metadata["manual_prices"] = manual_prices
            cur.execute(
                """
                insert into public.revenue_log (
                  client_id, scope_request_id, event_type, category,
                  list_value_cents, quoted_cents, rush_fee_cents, currency, actor, metadata
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    req["client_id"],
                    request_id,
                    event_type,
                    category,
                    total_cents,
                    quoted_cents,
                    rush_fee_cents,
                    req["currency"],
                    actor,
                    Jsonb(metadata),
                ),
            )

        view = self.get_request_view(request_id)
        if view is None:  # pragma: no cover - row was just locked/updated
            raise RuntimeError("scope request disappeared after decision")
        return DecisionOutcome(request=view, reminder_due_at=reminder_due_at)

    # ------------------------------------------------------------------
    # Client approval / decline (simulated or email-reply driven)
    # ------------------------------------------------------------------
    _APPROVE_PATTERNS = (
        "approved",
        "approve",
        "sounds good",
        "go ahead",
        "let's do it",
        "lets do it",
        "yes please",
    )
    _DECLINE_PATTERNS = ("decline", "no thanks", "not now", "pass for now", "not interested")

    @classmethod
    def classify_client_reply(cls, text: str) -> str | None:
        lowered = f" {text.lower().strip()} "
        if any(f" {p} " in lowered or lowered.strip().startswith(p) for p in cls._DECLINE_PATTERNS):
            return "declined"
        if any(f" {p} " in lowered or lowered.strip().startswith(p) for p in cls._APPROVE_PATTERNS):
            return "approved"
        return None

    def record_client_response(
        self, request_id: UUID, response: str, *, actor: str = "client"
    ) -> ScopeRequestView:
        if response not in {"approved", "declined"}:
            raise InvalidInputError("response must be 'approved' or 'declined'")
        with self._tx() as cur:
            cur.execute(
                "select * from public.scope_requests where id = %s for update", (request_id,)
            )
            req = cur.fetchone()
            if req is None:
                raise NotFoundError("scope request not found")
            if req["decision"] != "quote" or req["status"] not in CLIENT_REPLY_STATUSES:
                raise ConflictError(
                    "only a quoted request awaiting the client's reply can be approved or declined"
                )
            now = datetime.now(UTC)
            if response == "approved":
                status, event_type, category, quoted_cents = (
                    "client_approved",
                    "client_approved",
                    "approved",
                    req["total_cents"],
                )
            else:
                status, event_type, category, quoted_cents = (
                    "client_declined",
                    "client_declined",
                    "declined",
                    0,
                )
            cur.execute(
                """
                update public.scope_requests
                set status = %s, reminder_due_at = null
                where id = %s
                """,
                (status, request_id),
            )
            cur.execute(
                """
                insert into public.revenue_log (
                  client_id, scope_request_id, event_type, category,
                  list_value_cents, quoted_cents, rush_fee_cents, currency, actor, metadata
                ) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    req["client_id"],
                    request_id,
                    event_type,
                    category,
                    req["total_cents"],
                    quoted_cents,
                    req["rush_fee_cents"],
                    req["currency"],
                    actor,
                    Jsonb({"recorded_at": now.isoformat()}),
                ),
            )
        view = self.get_request_view(request_id)
        if view is None:  # pragma: no cover
            raise RuntimeError("scope request disappeared after client response")
        return view

    # ------------------------------------------------------------------
    # 48-hour follow-up reminder (stages a follow-up draft, never sends)
    # ------------------------------------------------------------------
    def find_due_reminder_ids(self, *, now: datetime | None = None, limit: int = 50) -> list[UUID]:
        current = (now or datetime.now(UTC)).astimezone(UTC)
        safe_limit = max(1, min(limit, 200))
        with self._tx() as cur:
            cur.execute(
                """
                select id from public.scope_requests
                where status = 'draft_staged'
                  and decision = 'quote'
                  and reminder_due_at is not null
                  and reminder_due_at <= %s
                  and reminder_sent_at is null
                order by reminder_due_at
                limit %s
                """,
                (current, safe_limit),
            )
            return [row["id"] for row in cur.fetchall()]

    def dispatch_due_reminders(
        self,
        *,
        agency_name: str = "Scope & Ledger Studio",
        now: datetime | None = None,
        limit: int = 50,
    ) -> list[ReminderOutcome]:
        """Stage follow-up drafts for every quote whose reminder is due.

        Idempotent: record_reminder checks status/flags under a row lock.
        """
        outcomes: list[ReminderOutcome] = []
        for request_id in self.find_due_reminder_ids(now=now, limit=limit):
            outcome = self.record_reminder(request_id, agency_name=agency_name)
            if outcome.reminded:
                outcomes.append(outcome)
        return outcomes

    def record_reminder(
        self, request_id: UUID, *, force: bool = False, agency_name: str = "Scope & Ledger Studio"
    ) -> ReminderOutcome:
        with self._tx() as cur:
            cur.execute(
                "select * from public.scope_requests where id = %s for update", (request_id,)
            )
            req = cur.fetchone()
            if req is None:
                raise NotFoundError("scope request not found")
            if req["decision"] != "quote" or req["status"] != "draft_staged":
                return ReminderOutcome(
                    reminded=False,
                    request=None,
                    reason="request is not an open quote awaiting the client",
                )
            if req["reminder_sent_at"] is not None:
                return ReminderOutcome(
                    reminded=False,
                    request=None,
                    reminder_sent_at=req["reminder_sent_at"],
                    reason="follow-up was already staged",
                )
            now = datetime.now(UTC)
            due = req["reminder_due_at"]
            if not force and (due is None or due > now):
                return ReminderOutcome(
                    reminded=False, request=None, reason="follow-up is not due yet"
                )

            cur.execute("select * from public.clients where id = %s", (req["client_id"],))
            client = Client.model_validate(cur.fetchone())
            draft = render_follow_up_draft(
                contact_name=client.primary_contact_name,
                summary=req["extraction"].get("summary", "") if req["extraction"] else "",
                total_cents=req["total_cents"],
                agency_name=agency_name,
                currency=req["currency"],
            )
            cur.execute(
                """
                update public.scope_requests
                set draft_subject = %s,
                    draft_body = %s,
                    draft_staged_at = %s,
                    reminder_sent_at = %s
                where id = %s
                """,
                (draft.subject, draft.body, now, now, request_id),
            )
            cur.execute(
                """
                insert into public.revenue_log (
                  client_id, scope_request_id, event_type, category,
                  list_value_cents, quoted_cents, rush_fee_cents, currency, actor, metadata
                ) values (%s, %s, 'reminder_sent', null, %s, %s, 0, %s, 'system', %s)
                """,
                (
                    req["client_id"],
                    request_id,
                    req["total_cents"],
                    req["total_cents"],
                    req["currency"],
                    Jsonb({"draft_only": True, "force": force}),
                ),
            )
        view = self.get_request_view(request_id)
        return ReminderOutcome(reminded=True, request=view, reminder_sent_at=now)

    # ------------------------------------------------------------------
    # Revenue tracker
    # ------------------------------------------------------------------
    def get_revenue_tracker(self, *, limit: int = 100) -> RevenueTrackerView:
        limit = max(1, min(limit, 500))
        with self._tx() as cur:
            cur.execute(
                "select coalesce(sum(revenue_protected_cents), 0)::bigint as revenue_protected_cents, "
                "coalesce(sum(quoted_cents), 0)::bigint as quoted_cents, "
                "coalesce(sum(approved_cents), 0)::bigint as approved_cents, "
                "coalesce(sum(absorbed_goodwill_cents), 0)::bigint as absorbed_goodwill_cents, "
                "coalesce(sum(parked_cents), 0)::bigint as parked_cents, "
                "coalesce(sum(declined_cents), 0)::bigint as declined_cents, "
                "coalesce(sum(protected_request_count), 0)::bigint as protected_request_count "
                "from public.revenue_summary where currency = 'USD'"
            )
            summary_row = cur.fetchone()
            summary = RevenueSummaryView(**(summary_row or {}))
            cur.execute(
                """
                select l.*, c.name as client_name
                from public.revenue_log l
                join public.clients c on c.id = l.client_id
                order by l.entry_no desc
                limit %s
                """,
                (limit,),
            )
            events = [RevenueEventView.model_validate(row) for row in cur.fetchall()]
        return RevenueTrackerView(summary=summary, events=events)


def repository_from_settings(settings: Settings) -> Repository:
    return Repository(settings.database_url)
