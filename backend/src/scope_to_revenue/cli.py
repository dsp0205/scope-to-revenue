"""Command-line entry point for local development and demos."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from .config import Settings, get_settings
from .extraction import Extractor, create_extractor
from .pipeline import Pipeline, list_scenarios
from .repository import Repository
from .spend import PostgresSpendGuard


def _build_pipeline(settings: Settings) -> tuple[Repository, Pipeline]:
    repo = Repository(settings.database_url)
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
    return repo, Pipeline(repo, extractor, settings=settings)


def _print(payload: Any) -> None:
    if hasattr(payload, "model_dump"):
        payload = payload.model_dump(mode="json")
    print(json.dumps(payload, indent=2, ensure_ascii=False))


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")
    return 0


def _cmd_scenarios(_: argparse.Namespace) -> int:
    _print([s.model_dump(mode="json") for s in list_scenarios()])
    return 0


def _cmd_run_scenario(args: argparse.Namespace) -> int:
    settings = get_settings()
    _, pipeline = _build_pipeline(settings)
    result = pipeline.ingest_scenario(args.scenario_id, fresh_message_id=args.fresh)
    _print(result)
    return 0 if result.status == "accepted" else 1


def _cmd_list(args: argparse.Namespace) -> int:
    settings = get_settings()
    repo = Repository(settings.database_url)
    views = repo.list_request_views(status=args.status, limit=args.limit)
    _print([v.model_dump(mode="json") for v in views])
    return 0


def _cmd_reminders(args: argparse.Namespace) -> int:
    settings = get_settings()
    repo = Repository(settings.database_url)
    outcomes = repo.dispatch_due_reminders(agency_name=settings.agency_name)
    _print(
        [
            {
                "request_id": str(o.request.id) if o.request else None,
                "reminded": o.reminded,
            }
            for o in outcomes
        ]
    )
    return 0


def _cmd_revenue(args: argparse.Namespace) -> int:
    settings = get_settings()
    repo = Repository(settings.database_url)
    _print(repo.get_revenue_tracker(limit=args.limit))
    return 0


def _cmd_reset_demo(_: argparse.Namespace) -> int:
    settings = get_settings()
    repo = Repository(settings.database_url)
    _print({"deleted_requests": repo.reset_demo_requests()})
    return 0


def _cmd_mcp(_: argparse.Namespace) -> int:
    from .mcp_server import main as mcp_main

    mcp_main()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="scope-to-revenue", description="Scope-to-Revenue backend CLI"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the FastAPI server")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=_cmd_serve)

    scenarios = sub.add_parser("scenarios", help="list demo scenarios")
    scenarios.set_defaults(func=_cmd_scenarios)

    run_scenario = sub.add_parser("run-scenario", help="ingest a demo scenario")
    run_scenario.add_argument("scenario_id")
    run_scenario.add_argument("--fresh", action="store_true", help="use a unique Message-ID")
    run_scenario.set_defaults(func=_cmd_run_scenario)

    list_cmd = sub.add_parser("list", help="list scope requests")
    list_cmd.add_argument("--status", default=None)
    list_cmd.add_argument("--limit", type=int, default=50)
    list_cmd.set_defaults(func=_cmd_list)

    reminders = sub.add_parser("dispatch-reminders", help="stage due follow-up drafts")
    reminders.set_defaults(func=_cmd_reminders)

    revenue = sub.add_parser("revenue", help="show revenue tracker JSON")
    revenue.add_argument("--limit", type=int, default=50)
    revenue.set_defaults(func=_cmd_revenue)

    reset = sub.add_parser("reset-demo", help="delete demo requests + ledger rows")
    reset.set_defaults(func=_cmd_reset_demo)

    mcp = sub.add_parser("mcp", help="run the MCP stdio server")
    mcp.set_defaults(func=_cmd_mcp)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
