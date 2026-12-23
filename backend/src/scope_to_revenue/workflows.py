"""Durable 48-hour follow-up scheduling.

Two interchangeable paths:

* ``DBOSReminderScheduler`` (DBOS_ENABLED=true): starts a durable DBOS workflow
  that sleeps for the delay and then stages a follow-up draft. DBOS persists
  the timer in its system database, so it survives a process restart.
* ``NoopReminderScheduler`` (default local dev): the API's lightweight poller
  calls ``Repository.dispatch_due_reminders`` periodically.

Both paths call ``Repository.record_reminder``, which is idempotent and only
stages a draft (never sends email).
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

from .config import Settings
from .repository import ReminderOutcome, Repository

logger = logging.getLogger(__name__)


class ReminderScheduler(Protocol):
    def schedule_quote_followup(self, request_id: UUID, due_at: datetime) -> str | None: ...

    def shutdown(self) -> None: ...


class NoopReminderScheduler:
    """In-process fallback: nothing durable is scheduled; the poller dispatches."""

    def schedule_quote_followup(self, request_id: UUID, due_at: datetime) -> str | None:
        del request_id, due_at
        return None

    def shutdown(self) -> None:
        return None


class DBOSReminderScheduler:
    """Durable timers via DBOS workflows."""

    def __init__(self, settings: Settings, repo: Repository) -> None:
        from dbos import DBOS, DBOSConfig, SetWorkflowID

        system_database_url = settings.dbos_system_database_url or settings.database_url
        self._dbos = DBOS(
            config=DBOSConfig(
                name="scope-to-revenue",
                system_database_url=system_database_url,
                dbos_system_schema=settings.dbos_system_schema,
                log_level="WARNING",
            )
        )
        self._dbos.launch()
        self._repo = repo
        self._agency_name = settings.agency_name
        self._set_workflow_id = SetWorkflowID

        @DBOS.workflow(name="quote_followup")
        async def quote_followup(request_id: str, delay_seconds: float) -> bool:
            await DBOS.sleep_async(max(0.0, delay_seconds))
            outcome: ReminderOutcome = repo.record_reminder(
                UUID(request_id), force=True, agency_name=self._agency_name
            )
            return outcome.reminded

        self._workflow = quote_followup

    def schedule_quote_followup(self, request_id: UUID, due_at: datetime) -> str | None:
        delay = max(0.0, (due_at - datetime.now(UTC)).total_seconds())
        workflow_id = f"quote-followup-{request_id}-{uuid.uuid4().hex[:8]}"
        with self._set_workflow_id(workflow_id):
            handle = self._dbos.start_workflow(self._workflow, str(request_id), delay)
        return handle.get_workflow_id()

    def shutdown(self) -> None:
        try:
            self._dbos.destroy()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            logger.exception("failed to shut down DBOS cleanly")


def build_scheduler(settings: Settings, repo: Repository) -> ReminderScheduler:
    if settings.dbos_enabled:
        return DBOSReminderScheduler(settings, repo)
    return NoopReminderScheduler()
