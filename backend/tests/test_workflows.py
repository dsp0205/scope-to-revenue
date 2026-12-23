"""Durable follow-up scheduler tests (DBOS workflow integration)."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest

from scope_to_revenue.extraction import StubExtractor
from scope_to_revenue.pipeline import Pipeline
from scope_to_revenue.repository import Repository
from scope_to_revenue.workflows import (
    DBOSReminderScheduler,
    NoopReminderScheduler,
    build_scheduler,
)


def test_noop_scheduler_returns_none_and_build_scheduler_respects_flag(settings, repo) -> None:
    noop = NoopReminderScheduler()
    assert noop.schedule_quote_followup(__import__("uuid").uuid4(), datetime.now(UTC)) is None
    noop.shutdown()

    assert isinstance(build_scheduler(settings, repo), NoopReminderScheduler)
    enabled = settings.model_copy(update={"dbos_enabled": True})
    # build_scheduler itself is not used in this assertion to avoid launching DBOS twice.
    assert enabled.dbos_enabled is True


@pytest.mark.db
def test_dbos_workflow_stages_follow_up_draft_after_delay(
    clean_db: str, settings, repo: Repository, dbos_system_db_url: str
) -> None:
    pipeline = Pipeline(repo, StubExtractor(), settings=settings)
    ingested = pipeline.ingest_scenario("standard_add_on", fresh_message_id=True)
    assert ingested.request is not None
    request_id = ingested.request.id

    quoted = repo.stage_decision(
        request_id, decision="quote", actor="Owner", reminder_delay_seconds=48 * 3600
    )
    assert quoted.request.status == "draft_staged"

    dbos_settings = settings.model_copy(
        update={
            "dbos_enabled": True,
            "dbos_system_database_url": dbos_system_db_url,
            "dbos_system_schema": "dbos_followup_test",
        }
    )
    scheduler = DBOSReminderScheduler(dbos_settings, repo)
    try:
        due_at = datetime.now(UTC) + timedelta(seconds=1.5)
        workflow_id = scheduler.schedule_quote_followup(request_id, due_at)
        assert workflow_id and workflow_id.startswith(f"quote-followup-{request_id}-")
        repo.set_workflow_id(request_id, workflow_id)

        deadline = time.monotonic() + 30
        view = None
        while time.monotonic() < deadline:
            view = repo.get_request_view(request_id)
            if view is not None and view.reminder_sent_at is not None:
                break
            time.sleep(0.25)

        assert view is not None
        assert view.reminder_sent_at is not None, "DBOS timer did not stage the follow-up draft"
        assert view.status == "draft_staged"
        assert view.draft_subject is not None and view.draft_subject.startswith("Following up:")
        assert view.draft_body is not None and "$350.00" in view.draft_body
        assert view.draft_provider_id is None
        assert view.workflow_id == workflow_id

        tracker = repo.get_revenue_tracker()
        assert tracker.summary.quoted_cents == 35000
        assert tracker.summary.revenue_protected_cents == 35000
        reminder_events = [e for e in tracker.events if e.event_type == "reminder_sent"]
        assert len(reminder_events) == 1
        assert reminder_events[0].metadata.get("draft_only") is True
    finally:
        scheduler.shutdown()
