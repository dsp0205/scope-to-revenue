"""FastAPI application: public playground, signed email webhook, owner API.

Draft-only guarantee: there is no send endpoint and no provider send call in
this codebase. Replies exist only as drafts in Postgres.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from .config import DEFAULT_DEV_OWNER_KEY, Settings, get_settings
from .errors import (
    ConflictError,
    InvalidInputError,
    ManualPricingRequiredError,
    NotFoundError,
    ScopeToRevenueError,
)
from .extraction import Extractor, create_extractor
from .pipeline import Pipeline, build_scenario_email, list_scenarios, load_scenarios
from .providers import (
    ProviderPayloadError,
    WebhookConfigError,
    WebhookVerificationError,
    build_provider,
    verify_provider_signature,
)
from .ratelimit import SlidingWindowRateLimiter
from .repository import Repository
from .schemas import (
    ApiResponse,
    ClientResponseInput,
    DecisionInput,
    DecisionResult,
    IngestResult,
    PlaygroundRunInput,
    ReminderDispatchResult,
    ReminderResult,
    RequestStatus,
    RevenueTrackerView,
    ScenarioRunResult,
    ScenarioSummary,
    ScopeRequestView,
)
from .spend import PostgresSpendGuard
from .workflows import ReminderScheduler, build_scheduler

logger = logging.getLogger(__name__)


def _error_envelope(message: str, *, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"success": False, "data": None, "error": message, "meta": meta}


def _database_target_fingerprint(url: str) -> str:
    """Non-secret summary of the configured DB URI for startup diagnostics."""
    import hashlib
    from urllib.parse import unquote, urlsplit

    try:
        parsed = urlsplit(url)
    except ValueError:
        return "unparseable"
    username = unquote(parsed.username or "")
    role, _, tenant = username.partition(".")
    password = unquote(parsed.password or "")
    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    return (
        f"host={parsed.hostname} port={parsed.port} db={parsed.path.lstrip('/')!r} "
        f"role={role!r} tenant_len={len(tenant)} pw_len={len(password)} "
        f"query={parsed.query!r} url_len={len(url)} sha256={digest}"
    )


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded.strip():
        return forwarded.split(",", 1)[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


async def _reminder_poll_loop(repo: Repository, settings: Settings, stop: asyncio.Event) -> None:
    """Fallback when DBOS is disabled: stage due follow-up drafts periodically."""
    while not stop.is_set():
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), timeout=settings.reminder_poll_seconds)
        if stop.is_set():
            return
        try:
            outcomes = await asyncio.to_thread(
                repo.dispatch_due_reminders, agency_name=settings.agency_name
            )
            if outcomes:
                logger.info("staged %d due follow-up draft(s)", len(outcomes))
        except Exception:  # noqa: BLE001 - poller must survive transient DB errors
            logger.exception("reminder poll failed")


def create_app(
    settings: Settings | None = None,
    *,
    repo: Repository | None = None,
    extractor: Extractor | None = None,
    scheduler: ReminderScheduler | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    logger.warning("database target: %s", _database_target_fingerprint(settings.database_url))
    repository = repo or Repository(settings.database_url)
    if extractor is None:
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
        resolved_extractor = create_extractor(settings, spend_guard=guard)
    else:
        resolved_extractor = extractor
    pipeline = Pipeline(repository, resolved_extractor, settings=settings)
    limiter = SlidingWindowRateLimiter(
        limit=settings.playground_rate_limit,
        window_seconds=settings.playground_rate_window_seconds,
    )
    owns_scheduler = scheduler is None

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active_scheduler = scheduler or build_scheduler(settings, repository)
        app.state.scheduler = active_scheduler
        stop = asyncio.Event()
        poll_task: asyncio.Task[None] | None = None
        if not settings.dbos_enabled:
            poll_task = asyncio.create_task(_reminder_poll_loop(repository, settings, stop))
        try:
            yield
        finally:
            stop.set()
            if poll_task is not None:
                poll_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                    await poll_task
            if owns_scheduler:
                active_scheduler.shutdown()

    app = FastAPI(title="Scope-to-Revenue API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.repo = repository
    app.state.pipeline = pipeline
    app.state.limiter = limiter
    app.state.scheduler = scheduler

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Authorization", "Content-Type"],
    )

    # ------------------------------------------------------------------
    # Error envelope handlers
    # ------------------------------------------------------------------
    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return JSONResponse(status_code=404, content=_error_envelope(str(exc)))

    @app.exception_handler(ConflictError)
    async def _conflict(_: Request, exc: ConflictError) -> JSONResponse:
        return JSONResponse(status_code=409, content=_error_envelope(str(exc)))

    @app.exception_handler(ManualPricingRequiredError)
    async def _manual(_: Request, exc: ManualPricingRequiredError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content=_error_envelope(str(exc), meta={"item_ids": exc.item_ids}),
        )

    @app.exception_handler(InvalidInputError)
    async def _invalid(_: Request, exc: InvalidInputError) -> JSONResponse:
        return JSONResponse(status_code=400, content=_error_envelope(str(exc)))

    @app.exception_handler(ScopeToRevenueError)
    async def _domain(_: Request, exc: ScopeToRevenueError) -> JSONResponse:
        return JSONResponse(status_code=400, content=_error_envelope(str(exc)))

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "loc": ".".join(str(part) for part in error.get("loc", [])),
                "msg": error.get("msg", ""),
            }
            for error in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content=_error_envelope("request validation failed", meta={"errors": details}),
        )

    @app.exception_handler(HTTPException)
    async def _http(_: Request, exc: HTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_envelope(str(exc.detail)),
            headers=exc.headers,
        )

    # ------------------------------------------------------------------
    # Auth dependency
    # ------------------------------------------------------------------
    def require_owner(request: Request) -> None:
        cfg: Settings = request.app.state.settings
        expected = cfg.owner_access_key.strip()
        if cfg.is_production and (not expected or expected == DEFAULT_DEV_OWNER_KEY):
            raise HTTPException(status_code=503, detail="OWNER_ACCESS_KEY is not configured")
        header = request.headers.get("authorization", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if not token or not expected or not hmac.compare_digest(token, expected):
            raise HTTPException(
                status_code=401,
                detail="owner access key required",
                headers={"WWW-Authenticate": "Bearer"},
            )

    owner = Depends(require_owner)

    # ------------------------------------------------------------------
    # Public endpoints
    # ------------------------------------------------------------------
    @app.get("/api/health", response_model=ApiResponse[dict[str, Any]])
    def health(request: Request) -> ApiResponse[dict[str, Any]]:
        cfg: Settings = request.app.state.settings
        db_ok = repository.ping()
        return ApiResponse(
            data={
                "status": "ok" if db_ok else "degraded",
                "environment": cfg.app_env,
                "llm_enabled": cfg.use_llm,
                "email_provider": cfg.email_provider,
                "dbos_enabled": cfg.dbos_enabled,
            }
        )

    @app.get("/api/scenarios", response_model=ApiResponse[list[ScenarioSummary]])
    def scenarios() -> ApiResponse[list[ScenarioSummary]]:
        return ApiResponse(data=list_scenarios())

    @app.get("/api/meta", response_model=ApiResponse[dict[str, Any]], dependencies=[owner])
    def meta(request: Request) -> ApiResponse[dict[str, Any]]:
        cfg: Settings = request.app.state.settings
        return ApiResponse(
            data={
                "agency_name": cfg.agency_name,
                "owner_name": cfg.owner_name,
                "owner_email": cfg.owner_email,
                "demo_client_slug": cfg.demo_client_slug,
                "llm_mode": "pydantic-ai" if cfg.use_llm else "deterministic-stub",
                "email_provider": cfg.email_provider,
                "reminder_delay_seconds": cfg.reminder_delay_seconds,
                "dbos_enabled": cfg.dbos_enabled,
                "draft_only": True,
            }
        )

    @app.post("/api/playground/run", response_model=ApiResponse[ScenarioRunResult])
    def playground_run(
        payload: PlaygroundRunInput, request: Request, response: Response
    ) -> ApiResponse[ScenarioRunResult]:
        cfg: Settings = request.app.state.settings
        limiter: SlidingWindowRateLimiter = request.app.state.limiter
        allowed, retry_after = limiter.check(_client_key(request))
        if not allowed:
            raise HTTPException(
                status_code=429,
                detail="playground rate limit reached; try again shortly",
                headers={"Retry-After": str(retry_after)},
            )
        if payload.scenario_id:
            scenario = load_scenarios().get(payload.scenario_id)
            if scenario is None:
                raise NotFoundError(f"unknown scenario: {payload.scenario_id!r}")
            email = build_scenario_email(scenario, fresh_message_id=True)
            scenario_id = scenario.id
        else:
            assert payload.email is not None
            custom = payload.email
            provider = build_provider(cfg, "console")
            received_at = datetime.now(UTC)
            parsed = provider.parse(
                {
                    "from": f"{custom.from_name} <{custom.from_email}>"
                    if custom.from_name
                    else custom.from_email,
                    "from_name": custom.from_name,
                    "to": cfg.agency_from_email,
                    "subject": custom.subject,
                    "body_text": custom.body_text,
                    "received_at": received_at.isoformat(),
                    "rfc_message_id": f"<playground-{datetime.now(UTC).timestamp():.6f}@scope-to-revenue.example>",
                }
            )
            if parsed.email is None:  # pragma: no cover
                raise InvalidInputError("could not parse custom email")
            email = parsed.email
            scenario_id = "custom"

        result = pipeline.ingest_email(email, prefer_demo_slug=cfg.demo_client_slug)
        if result.status != "accepted" or result.request is None:
            if result.status == "duplicate":
                response.headers["X-Duplicate"] = "true"
            raise ConflictError(result.reason or "email was not accepted")
        return ApiResponse(
            data=ScenarioRunResult(
                run_id=str(result.request.id),
                scenario_id=scenario_id,
                request=result.request,
                steps=result.trace,
            )
        )

    @app.post("/api/webhooks/email/{provider}", response_model=ApiResponse[IngestResult])
    async def email_webhook(provider: str, request: Request) -> ApiResponse[IngestResult]:
        cfg: Settings = request.app.state.settings
        if provider not in {"console", "agentmail", "resend"}:
            raise NotFoundError(f"unknown email provider: {provider!r}")
        if provider == "console" and cfg.is_production:
            raise NotFoundError("console email provider is disabled in production")

        raw_body = await request.body()
        headers = {key: value for key, value in request.headers.items()}
        try:
            verify_provider_signature(provider, settings=cfg, raw_body=raw_body, headers=headers)
        except WebhookConfigError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except WebhookVerificationError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise InvalidInputError("webhook body must be valid JSON") from exc
        if not isinstance(payload, dict):
            raise InvalidInputError("webhook body must be a JSON object")

        adapter = build_provider(cfg, provider)
        try:
            parsed = adapter.parse(payload)
        except (ProviderPayloadError, ValidationError) as exc:
            raise InvalidInputError(f"invalid {provider} payload: {exc}") from exc
        if parsed.email is None:
            return ApiResponse(
                data=IngestResult(
                    status="ignored",
                    reason=parsed.ignore_reason or "event ignored",
                    trace=[f"Webhook event {parsed.event_type!r} ignored"],
                )
            )
        result = pipeline.ingest_email(parsed.email)
        return ApiResponse(data=result)

    # ------------------------------------------------------------------
    # Owner endpoints
    # ------------------------------------------------------------------
    @app.get(
        "/api/requests",
        response_model=ApiResponse[list[ScopeRequestView]],
        dependencies=[owner],
    )
    def list_requests(
        request: Request,
        status: Annotated[RequestStatus | None, Query()] = None,
        limit: Annotated[int, Query(ge=1, le=200)] = 100,
        demo_only: Annotated[bool, Query()] = False,
    ) -> ApiResponse[list[ScopeRequestView]]:
        repo_instance: Repository = request.app.state.repo
        items = repo_instance.list_request_views(status=status, demo_only=demo_only, limit=limit)
        return ApiResponse(data=items, meta={"count": len(items)})

    @app.get(
        "/api/requests/{request_id}",
        response_model=ApiResponse[ScopeRequestView],
        dependencies=[owner],
    )
    def get_request(request_id: str, request: Request) -> ApiResponse[ScopeRequestView]:
        repo_instance: Repository = request.app.state.repo
        from uuid import UUID

        try:
            parsed_id = UUID(request_id)
        except ValueError as exc:
            raise NotFoundError("scope request not found") from exc
        view = repo_instance.get_request_view(parsed_id)
        if view is None:
            raise NotFoundError("scope request not found")
        return ApiResponse(data=view)

    @app.post(
        "/api/requests/{request_id}/decision",
        response_model=ApiResponse[DecisionResult],
        dependencies=[owner],
    )
    async def decide_request(
        request_id: str, payload: DecisionInput, request: Request
    ) -> ApiResponse[DecisionResult]:
        from uuid import UUID

        cfg: Settings = request.app.state.settings
        repo_instance: Repository = request.app.state.repo
        schedule = request.app.state.scheduler
        try:
            parsed_id = UUID(request_id)
        except ValueError as exc:
            raise NotFoundError("scope request not found") from exc

        outcome = await asyncio.to_thread(
            repo_instance.stage_decision,
            parsed_id,
            decision=payload.decision,
            actor=(payload.actor or cfg.owner_name).strip() or cfg.owner_name,
            manual_prices=payload.manual_prices,
            note=payload.note,
            agency_name=cfg.agency_name,
            reminder_delay_seconds=cfg.reminder_delay_seconds,
        )
        view = outcome.request
        if outcome.reminder_due_at is not None and schedule is not None:
            try:
                workflow_id = await asyncio.to_thread(
                    schedule.schedule_quote_followup, parsed_id, outcome.reminder_due_at
                )
                if workflow_id:
                    await asyncio.to_thread(repo_instance.set_workflow_id, parsed_id, workflow_id)
                    view = repo_instance.get_request_view(parsed_id) or view
            except Exception:  # noqa: BLE001 - poller will still dispatch the due draft
                logger.exception("failed to schedule durable follow-up; using poller fallback")
        summary = await asyncio.to_thread(repo_instance.get_revenue_tracker, limit=1)
        return ApiResponse(data=DecisionResult(request=view, revenue=summary.summary))

    @app.post(
        "/api/requests/{request_id}/client-response",
        response_model=ApiResponse[ScopeRequestView],
        dependencies=[owner],
    )
    def client_response(
        request_id: str, payload: ClientResponseInput, request: Request
    ) -> ApiResponse[ScopeRequestView]:
        from uuid import UUID

        repo_instance: Repository = request.app.state.repo
        try:
            parsed_id = UUID(request_id)
        except ValueError as exc:
            raise NotFoundError("scope request not found") from exc
        view = repo_instance.record_client_response(
            parsed_id, payload.response, actor="client (simulated from dashboard)"
        )
        return ApiResponse(data=view)

    @app.post(
        "/api/requests/{request_id}/reminder",
        response_model=ApiResponse[ReminderResult],
        dependencies=[owner],
    )
    def stage_reminder(request_id: str, request: Request) -> ApiResponse[ReminderResult]:
        from uuid import UUID

        cfg: Settings = request.app.state.settings
        repo_instance: Repository = request.app.state.repo
        try:
            parsed_id = UUID(request_id)
        except ValueError as exc:
            raise NotFoundError("scope request not found") from exc
        outcome = repo_instance.record_reminder(parsed_id, force=True, agency_name=cfg.agency_name)
        return ApiResponse(
            data=ReminderResult(
                request_id=parsed_id,
                reminded=outcome.reminded,
                reminder_sent_at=outcome.reminder_sent_at,
                reason=outcome.reason,
            )
        )

    @app.post(
        "/api/reminders/dispatch",
        response_model=ApiResponse[ReminderDispatchResult],
        dependencies=[owner],
    )
    def dispatch_reminders(request: Request) -> ApiResponse[ReminderDispatchResult]:
        cfg: Settings = request.app.state.settings
        repo_instance: Repository = request.app.state.repo
        outcomes = repo_instance.dispatch_due_reminders(agency_name=cfg.agency_name)
        ids = [outcome.request.id for outcome in outcomes if outcome.request is not None]
        return ApiResponse(data=ReminderDispatchResult(reminded=len(ids), request_ids=ids))

    @app.get(
        "/api/revenue",
        response_model=ApiResponse[RevenueTrackerView],
        dependencies=[owner],
    )
    def revenue(
        request: Request, limit: Annotated[int, Query(ge=1, le=500)] = 100
    ) -> ApiResponse[RevenueTrackerView]:
        repo_instance: Repository = request.app.state.repo
        return ApiResponse(data=repo_instance.get_revenue_tracker(limit=limit))

    @app.post(
        "/api/admin/reset-demo",
        response_model=ApiResponse[dict[str, Any]],
        dependencies=[owner],
    )
    def reset_demo(request: Request) -> ApiResponse[dict[str, Any]]:
        repo_instance: Repository = request.app.state.repo
        deleted = repo_instance.reset_demo_requests()
        return ApiResponse(data={"reset": True, "deleted_requests": deleted})

    return app


app = create_app()
