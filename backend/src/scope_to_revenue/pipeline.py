"""Email ingestion pipeline: dedupe -> filter -> extract -> pure-Python audit."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import psycopg

from .config import FIXTURES_DIR, Settings
from .errors import ScopeToRevenueError
from .extraction import ExtractionError, Extractor, SpendCapExceeded
from .filters import classify_inbound_email
from .pricing import audit_extraction
from .providers import ConsoleProvider, ProviderPayloadError
from .repository import Repository
from .schemas import InboundEmail, IngestResult, ScenarioSummary

SCENARIOS_PATH = FIXTURES_DIR / "scenarios.json"


@dataclass(frozen=True)
class Scenario:
    id: str
    label: str
    description: str
    email: dict[str, Any]
    expected: dict[str, Any]


@lru_cache(maxsize=4)
def load_scenarios(path: str | None = None) -> dict[str, Scenario]:
    source = SCENARIOS_PATH if path is None else path
    raw = json.loads(source.read_text(encoding="utf-8"))
    scenarios: dict[str, Scenario] = {}
    for entry in raw["scenarios"]:
        scenario = Scenario(
            id=entry["id"],
            label=entry["label"],
            description=entry["description"],
            email=entry["email"],
            expected=entry["expected"],
        )
        scenarios[scenario.id] = scenario
    return scenarios


def list_scenarios() -> list[ScenarioSummary]:
    return [
        ScenarioSummary(id=s.id, label=s.label, description=s.description)
        for s in load_scenarios().values()
    ]


def _fresh_message_id(message_id: str) -> str:
    """Return the same Message-ID with a unique suffix, for repeatable playground runs."""
    token = uuid.uuid4().hex[:12]
    if message_id.startswith("<") and "@" in message_id and message_id.endswith(">"):
        local, domain = message_id[1:-1].split("@", 1)
        return f"<{local}.{token}@{domain}>"
    return f"<{message_id.strip('<>')}.{token}@playground.local>"


def build_scenario_email(scenario: Scenario, *, fresh_message_id: bool = False) -> InboundEmail:
    payload = dict(scenario.email)
    if fresh_message_id:
        payload["rfc_message_id"] = _fresh_message_id(str(payload["rfc_message_id"]))
    payload["scenario_id"] = scenario.id
    try:
        parsed = ConsoleProvider().parse(payload)
    except ProviderPayloadError as exc:  # pragma: no cover - fixtures are validated by tests
        raise ValueError(f"invalid scenario fixture {scenario.id!r}: {exc}") from exc
    if parsed.email is None:  # pragma: no cover
        raise ValueError(f"scenario fixture {scenario.id!r} produced no email")
    return parsed.email


class Pipeline:
    def __init__(
        self,
        repo: Repository,
        extractor: Extractor,
        *,
        settings: Settings,
    ) -> None:
        self.repo = repo
        self.extractor = extractor
        self.settings = settings

    def ingest_email(
        self, email: InboundEmail, *, prefer_demo_slug: str | None = None
    ) -> IngestResult:
        """Run one inbound email through the pipeline.

        The very first I/O is the Message-ID dedupe insert. Duplicates return
        immediately and never reach extraction/AI.
        """
        trace: list[str] = [f"Received {email.rfc_message_id} from {email.from_email}"]

        try:
            outcome = self.repo.insert_inbound_email(email)
        except psycopg.errors.UniqueViolation:
            trace.append("Duplicate provider message id: skipped before extraction/AI")
            return IngestResult(
                status="duplicate",
                reason="duplicate provider message id",
                trace=trace,
            )

        if not outcome.inserted:
            trace.append("Duplicate RFC Message-ID: skipped before extraction/AI")
            return IngestResult(
                status="duplicate",
                reason=(f"RFC Message-ID already received (filter_status={outcome.filter_status})"),
                inbound_email_id=outcome.inbound_email_id,
                trace=trace,
            )
        trace.append("Message-ID newly recorded (dedupe passed)")

        accepted, ignore_reason = classify_inbound_email(email)
        if not accepted:
            self.repo.mark_inbound_email(outcome.inbound_email_id, "ignored", ignore_reason)
            trace.append(f"Ignored by automated-email filter: {ignore_reason}")
            return IngestResult(
                status="ignored",
                reason=ignore_reason,
                inbound_email_id=outcome.inbound_email_id,
                trace=trace,
            )
        trace.append("Passed automated-email filter")

        try:
            context = self.repo.resolve_context_for_sender(
                email.from_email, prefer_demo_slug=prefer_demo_slug
            )
        except ScopeToRevenueError as exc:
            self.repo.mark_inbound_email(outcome.inbound_email_id, "error", str(exc))
            trace.append(f"Routing failed: {exc}")
            return IngestResult(
                status="error",
                reason=str(exc),
                inbound_email_id=outcome.inbound_email_id,
                trace=trace,
            )
        trace.append(
            f"Loaded contract + rate card for {context.client.name} (pure Python pricing only)"
        )

        try:
            extraction = self.extractor.extract(
                email,
                contract=context.contract,
                clauses=context.clauses,
                rate_card=context.rate_card,
            )
        except SpendCapExceeded as exc:
            self.repo.mark_inbound_email(outcome.inbound_email_id, "error", str(exc))
            trace.append(f"Extraction blocked by spend guard: {exc}")
            return IngestResult(
                status="error",
                reason=str(exc),
                inbound_email_id=outcome.inbound_email_id,
                trace=trace,
            )
        except ExtractionError as exc:
            self.repo.mark_inbound_email(outcome.inbound_email_id, "error", str(exc))
            trace.append(f"Extraction failed: {exc}")
            return IngestResult(
                status="error",
                reason=str(exc),
                inbound_email_id=outcome.inbound_email_id,
                trace=trace,
            )
        except Exception as exc:
            self.repo.mark_inbound_email(outcome.inbound_email_id, "error", repr(exc)[:500])
            raise
        trace.append(
            f"Extraction produced {len(extraction.items)} item(s); no prices computed by AI"
        )

        audit = audit_extraction(
            extraction=extraction,
            contract=context.contract,
            clauses=context.clauses,
            rate_card=context.rate_card,
            received_at=email.received_at,
            from_email=email.from_email,
        )
        trace.append("Deterministic pricing applied from rate card + contract rush policy")
        if audit.sender_mismatch:
            trace.append("Sender mismatch flagged for owner review")
        if audit.has_manual_items:
            trace.append("Unlisted item(s) flagged MANUAL_PRICING_REQUIRED")
        if audit.rush_applied:
            trace.append("Requested deadline is under the rush threshold: rush fee applied")

        request_id = self.repo.create_audited_request(
            inbound_email_id=outcome.inbound_email_id,
            email_received_at=email.received_at,
            context=context,
            extraction=extraction,
            audit=audit,
        )
        trace.append("Staged in Review Queue; awaiting owner decision")
        view = self.repo.get_request_view(request_id)
        if view is None:  # pragma: no cover
            raise RuntimeError("audited request could not be loaded")
        return IngestResult(
            status="accepted",
            inbound_email_id=outcome.inbound_email_id,
            request=view,
            trace=trace,
        )

    def ingest_scenario(self, scenario_id: str, *, fresh_message_id: bool = False) -> IngestResult:
        scenario = load_scenarios().get(scenario_id)
        if scenario is None:
            raise ScopeToRevenueError(f"unknown scenario: {scenario_id!r}")
        email = build_scenario_email(scenario, fresh_message_id=fresh_message_id)
        return self.ingest_email(email, prefer_demo_slug=self.settings.demo_client_slug)
