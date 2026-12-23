"""FastMCP server tests: 4 tools, dedupe, draft-only decisions, revenue ledger."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from fastmcp import Client

from scope_to_revenue.extraction import StubExtractor
from scope_to_revenue.mcp_server import create_mcp_server
from scope_to_revenue.pipeline import Pipeline
from scope_to_revenue.repository import Repository
from scope_to_revenue.schemas import (
    Clause,
    ContractPolicy,
    ExtractionResult,
    RateCardItem,
)


class _CountingExtractor(StubExtractor):
    def __init__(self) -> None:
        self.calls = 0

    def extract(self, *args: Any, **kwargs: Any) -> ExtractionResult:
        self.calls += 1
        return super().extract(*args, **kwargs)


def _tool_text(result: Any) -> Any:
    """FastMCP Client.call_tool returns ToolResult with `.data` (structured output)."""
    if hasattr(result, "data"):
        return result.data
    return result


def test_mcp_server_exposes_exactly_four_tools(settings) -> None:
    server = create_mcp_server(settings)

    async def run() -> list[str]:
        async with Client(server) as client:
            tools = await client.list_tools()
            return [tool.name for tool in tools]

    names = asyncio.run(run())
    assert sorted(names) == sorted(
        [
            "audit_inbound_email",
            "get_pending_requests",
            "apply_owner_decision",
            "get_revenue_summary",
        ]
    )


def test_mcp_audit_dedupes_before_extraction_and_lists_pending(
    clean_db: str, settings, repo: Repository
) -> None:
    spy = _CountingExtractor()
    pipeline = Pipeline(repo, spy, settings=settings)
    server = create_mcp_server(settings, repo=repo, pipeline=pipeline)

    async def run() -> tuple[Any, Any, Any, Any]:
        async with Client(server) as client:
            first = _tool_text(
                await client.call_tool(
                    "audit_inbound_email",
                    {
                        "from_email": "maya@northstarcoffee.example",
                        "from_name": "Maya Lindqvist",
                        "subject": "Partner event landing page",
                        "body_text": (
                            "Could you build a partner event landing page by "
                            "Thursday, September 17 at 9:00 AM ET?"
                        ),
                        "rfc_message_id": "<mcp-dedupe-1@northstarcoffee.example>",
                        "received_at": "2026-09-14T14:05:00Z",
                    },
                )
            )
            duplicate = _tool_text(
                await client.call_tool(
                    "audit_inbound_email",
                    {
                        "from_email": "maya@northstarcoffee.example",
                        "subject": "Partner event landing page",
                        "body_text": "Same message redelivered.",
                        "rfc_message_id": "<mcp-dedupe-1@northstarcoffee.example>",
                    },
                )
            )
            pending = _tool_text(await client.call_tool("get_pending_requests", {}))
            return first, duplicate, pending, spy.calls

    first, duplicate, pending, calls = asyncio.run(run())
    assert first["status"] == "accepted"
    request = first["request"]
    assert request["rush_fee_cents"] == 8750
    assert request["total_cents"] == 43750
    assert any("pure Python pricing" in step for step in first["trace"])
    assert duplicate["status"] == "duplicate"
    assert duplicate["request"] is None
    assert calls == 1, "duplicate Message-ID must not reach the extractor"
    assert pending["count"] == 1
    assert pending["requests"][0]["id"] == request["id"]
    assert pending["requests"][0]["total_cents"] == 43750
    # Compact list payload omits the full body.
    assert "email_body" not in pending["requests"][0]


def test_mcp_owner_decision_stages_draft_only_and_logs_ledger(
    clean_db: str, settings, repo: Repository
) -> None:
    pipeline = Pipeline(repo, StubExtractor(), settings=settings)
    server = create_mcp_server(settings, repo=repo, pipeline=pipeline)

    async def run() -> tuple[Any, Any, Any, Any]:
        async with Client(server) as client:
            ingested = _tool_text(
                await client.call_tool(
                    "audit_inbound_email",
                    {
                        "from_email": "maya@northstarcoffee.example",
                        "subject": "One more landing page",
                        "body_text": "Could you build a landing page for our fall menu? No rush.",
                    },
                )
            )
            request_id = ingested["request"]["id"]
            bad = _tool_text(
                await client.call_tool(
                    "apply_owner_decision",
                    {"request_id": "not-a-uuid", "decision": "quote"},
                )
            )
            decided = _tool_text(
                await client.call_tool(
                    "apply_owner_decision",
                    {
                        "request_id": request_id,
                        "decision": "quote",
                        "note": "Quoted from MCP.",
                    },
                )
            )
            revenue = _tool_text(await client.call_tool("get_revenue_summary", {}))
            return ingested, bad, decided, revenue

    ingested, bad, decided, revenue = asyncio.run(run())
    assert ingested["status"] == "accepted"
    assert bad == {"success": False, "error": "invalid request_id"}
    assert decided["success"] is True
    request = decided["request"]
    assert request["status"] == "draft_staged"
    assert request["decision"] == "quote"
    assert request["draft_provider_id"] is None
    assert request["draft_subject"].startswith("Quote:")
    assert request["reminder_due_at"] is not None
    assert "$350.00" in request["draft_body"]

    assert revenue["summary"]["quoted_cents"] == 35000
    assert revenue["summary"]["revenue_protected_cents"] == 35000
    assert revenue["events"][0]["event_type"] == "decision_quote"
    assert revenue["events"][0]["list_value_cents"] == 35000


def test_mcp_manual_pricing_required_and_goodwill_logging(
    clean_db: str, settings, repo: Repository
) -> None:
    pipeline = Pipeline(repo, StubExtractor(), settings=settings)
    server = create_mcp_server(settings, repo=repo, pipeline=pipeline)

    async def run() -> tuple[Any, Any, Any]:
        async with Client(server) as client:
            ingested = _tool_text(
                await client.call_tool(
                    "audit_inbound_email",
                    {
                        "from_email": "maya@northstarcoffee.example",
                        "subject": "Podcast help",
                        "body_text": "Could you edit our podcast and set up the RSS feed?",
                    },
                )
            )
            request = ingested["request"]
            blocked = _tool_text(
                await client.call_tool(
                    "apply_owner_decision",
                    {"request_id": request["id"], "decision": "quote"},
                )
            )
            manual_item = next(
                i for i in request["items"] if i["pricing_status"] == "manual_pricing_required"
            )
            covered = _tool_text(
                await client.call_tool(
                    "apply_owner_decision",
                    {
                        "request_id": request["id"],
                        "decision": "absorb",
                        "manual_prices": {manual_item["id"]: 60000},
                    },
                )
            )
            return ingested, blocked, covered

    ingested, blocked, covered = asyncio.run(run())
    request = ingested["request"]
    assert request["has_manual_items"] is True
    assert request["total_cents"] == 0
    assert blocked["success"] is False
    assert blocked["manual_item_ids"] == [
        i["id"] for i in request["items"] if i["pricing_status"] == "manual_pricing_required"
    ]
    assert covered["success"] is True
    assert covered["request"]["total_cents"] == 60000
    assert covered["revenue"]["absorbed_goodwill_cents"] == 60000
    assert covered["revenue"]["revenue_protected_cents"] == 60000


@pytest.fixture(scope="module")
def _unused_contract_fixture(
    contract: ContractPolicy, clauses: list[Clause], rate_card: list[RateCardItem]
) -> None:
    """Keep the shared pure fixtures import-checked for this module."""
    assert contract.rush_fee_bps == 2500
    assert clauses and rate_card
