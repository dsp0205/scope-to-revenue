"""FastMCP server exposing the four owner/assistant tools.

Tools:
1. ``audit_inbound_email`` - run an inbound email through dedupe, extraction and
   pure-Python pricing, staging a request in the Review Queue.
2. ``get_pending_requests`` - list requests awaiting an owner decision or client reply.
3. ``apply_owner_decision`` - record Quote / Absorb as Goodwill / Park, stage a
   draft reply, and append the full list value to the revenue ledger.
4. ``get_revenue_summary`` - revenue-protected summary plus the append-only ledger.

The server never sends email: ``apply_owner_decision`` only stages drafts.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastmcp import FastMCP

from .config import Settings, get_settings
from .extraction import Extractor, create_extractor
from .pipeline import Pipeline
from .providers import ConsoleProvider, ProviderPayloadError
from .repository import Repository
from .schemas import (
    IngestResult,
    RequestStatus,
    ScopeRequestView,
)
from .spend import PostgresSpendGuard

OPEN_STATUSES: tuple[str, ...] = (
    "pending_analysis",
    "pending_decision",
    "draft_staged",
    "awaiting_client",
)


def _default_pipeline(settings: Settings, repo: Repository) -> Pipeline:
    guard = (
        PostgresSpendGuard(
            settings.database_url,
            daily_cap_usd=settings.llm_daily_spend_cap_usd,
            input_usd_per_million=settings.llm_input_usd_per_million,
            output_usd_per_million=settings.llm_output_usd_per_million,
        )
        if settings.use_llm
        else None
    )
    extractor: Extractor = create_extractor(settings, spend_guard=guard)
    return Pipeline(repo, extractor, settings=settings)


def _compact_request(view: ScopeRequestView) -> dict[str, Any]:
    """Smaller payload for list views (omits the email body and draft text)."""
    data = view.model_dump(
        mode="json",
        exclude={"email_body", "draft_body", "clauses_cited", "draft_provider_id"},
    )
    return data


def create_mcp_server(
    settings: Settings | None = None,
    *,
    repo: Repository | None = None,
    pipeline: Pipeline | None = None,
) -> FastMCP:
    settings = settings or get_settings()
    repository = repo or Repository(settings.database_url)
    active_pipeline = pipeline or _default_pipeline(settings, repository)
    mcp = FastMCP(
        "Scope to Revenue",
        instructions=(
            "Assistant tools for an agency owner. Inbound requests are audited against "
            "the signed contract and rate card with pure-Python pricing (no AI math). "
            "Decisions stage draft replies only; nothing is ever sent automatically."
        ),
    )

    @mcp.tool
    def audit_inbound_email(
        from_email: str,
        body_text: str,
        subject: str = "",
        from_name: str | None = None,
        to_email: str | None = None,
        rfc_message_id: str | None = None,
        received_at: str | None = None,
    ) -> dict[str, Any]:
        """Audit a new inbound client email against the contract and rate card.

        Deduplicates by RFC Message-ID before extraction. Unlisted items are
        flagged MANUAL_PRICING_REQUIRED rather than priced. Returns the staged
        request (or duplicate/ignored/error status) with a processing trace.
        """
        provider = ConsoleProvider()
        payload: dict[str, Any] = {
            "from": f"{from_name} <{from_email}>" if from_name else from_email,
            "to": to_email or settings.agency_from_email,
            "subject": subject,
            "body_text": body_text,
            "received_at": received_at or datetime.now(UTC).isoformat(),
            "rfc_message_id": (
                rfc_message_id or f"<mcp-{uuid.uuid4().hex}@scope-to-revenue.local>"
            ),
        }
        try:
            parsed = provider.parse(payload)
        except ProviderPayloadError as exc:
            return {"status": "error", "reason": str(exc), "trace": ["Payload rejected"]}
        if parsed.email is None:  # pragma: no cover
            return {"status": "error", "reason": "empty payload", "trace": []}
        result: IngestResult = active_pipeline.ingest_email(
            parsed.email, prefer_demo_slug=settings.demo_client_slug
        )
        return result.model_dump(mode="json")

    @mcp.tool
    def get_pending_requests(
        status: RequestStatus | None = None,
        limit: int = 25,
        include_demo: bool = True,
    ) -> dict[str, Any]:
        """List open scope requests (pending decision, draft staged, awaiting client).

        Optionally filter by one exact status. Never returns closed requests by default.
        """
        safe_limit = max(1, min(limit, 100))
        if status is not None:
            views = repository.list_request_views(status=status, limit=safe_limit)
        else:
            views = repository.list_request_views(
                statuses=OPEN_STATUSES, demo_only=not include_demo, limit=safe_limit
            )
        return {"count": len(views), "requests": [_compact_request(v) for v in views]}

    @mcp.tool
    def apply_owner_decision(
        request_id: str,
        decision: Literal["quote", "absorb", "park"],
        manual_prices: dict[str, int] | None = None,
        note: str | None = None,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Record the owner's decision and stage a draft reply (never sends email).

        decision: "quote" (invoice at list price), "absorb" (goodwill, full list
        value still logged), or "park" (defer; full list value still logged).
        manual_prices maps manual_pricing_required item ids to integer cents and
        is required when the request contains unlisted items.
        """
        try:
            parsed_id = UUID(request_id)
        except ValueError:
            return {"success": False, "error": "invalid request_id"}
        try:
            outcome = repository.stage_decision(
                parsed_id,
                decision=decision,
                actor=(actor or settings.owner_name).strip() or settings.owner_name,
                manual_prices=manual_prices or {},
                note=note,
                agency_name=settings.agency_name,
                reminder_delay_seconds=settings.reminder_delay_seconds,
            )
        except Exception as exc:  # noqa: BLE001 - return domain errors to the tool caller
            from .errors import ScopeToRevenueError

            if isinstance(exc, ScopeToRevenueError):
                payload: dict[str, Any] = {"success": False, "error": str(exc)}
                item_ids = getattr(exc, "item_ids", None)
                if item_ids:
                    payload["manual_item_ids"] = item_ids
                return payload
            raise
        tracker = repository.get_revenue_tracker(limit=1)
        return {
            "success": True,
            "request": outcome.request.model_dump(mode="json"),
            "revenue": tracker.summary.model_dump(mode="json"),
        }

    @mcp.tool
    def get_revenue_summary(limit: int = 25) -> dict[str, Any]:
        """Return revenue-protected totals and the latest append-only ledger events.

        Full list value is logged for every decision, including Goodwill and Park.
        """
        tracker = repository.get_revenue_tracker(limit=max(1, min(limit, 200)))
        return tracker.model_dump(mode="json")

    return mcp


def main() -> None:
    """Run the MCP server over stdio (used by MCP clients / assistants)."""
    server = create_mcp_server()
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
