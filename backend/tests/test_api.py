"""End-to-end API + Postgres integration tests (real DB, deterministic extractor)."""

from __future__ import annotations

import base64
import json
import time
from datetime import datetime
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from scope_to_revenue.app import create_app
from scope_to_revenue.config import DEFAULT_DEV_OWNER_KEY, Settings
from scope_to_revenue.extraction import StubExtractor
from scope_to_revenue.pipeline import load_scenarios
from scope_to_revenue.repository import Repository
from scope_to_revenue.webhooks import compute_signature

PLAYGROUND = "/api/playground/run"


class CountingExtractor(StubExtractor):
    def __init__(self) -> None:
        self.calls = 0

    def extract(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        self.calls += 1
        return super().extract(*args, **kwargs)


def _count(db_url: str, table: str) -> int:
    with psycopg.connect(db_url) as conn:
        row = conn.execute(f"select count(*) from public.{table}").fetchone()
    return int(row[0]) if row else 0


def _run_scenario(client: TestClient, scenario_id: str) -> dict:
    response = client.post(PLAYGROUND, json={"scenario_id": scenario_id})
    assert response.status_code == 200, response.text
    return response.json()["data"]["request"]


def _console_payload(**overrides: object) -> dict:
    payload: dict[str, object] = {
        "rfc_message_id": "<console-1@northstarcoffee.example>",
        "from": "Maya Lindqvist <maya@northstarcoffee.example>",
        "to": "studio@scope-to-revenue.example",
        "subject": "One more landing page",
        "body_text": "Could you build a landing page for our spring menu? No rush.",
        "received_at": "2026-09-14T14:05:00Z",
    }
    payload.update(overrides)
    return payload


# ---------------------------------------------------------------------------
# Public endpoints + auth
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_health_scenarios_and_meta(client: TestClient, auth: dict[str, str]) -> None:
    health = client.get("/api/health")
    assert health.status_code == 200
    data = health.json()
    assert data["success"] is True and data["data"]["status"] == "ok"
    assert data["data"]["llm_enabled"] is False

    scenarios = client.get("/api/scenarios").json()["data"]
    assert [s["id"] for s in scenarios] == [
        "standard_add_on",
        "rush_deadline",
        "mismatched_sender",
        "unlisted_request",
    ]

    meta = client.get("/api/meta", headers=auth).json()["data"]
    assert meta["draft_only"] is True
    assert meta["llm_mode"] == "deterministic-stub"
    assert meta["demo_client_slug"] == "northstar-coffee"


@pytest.mark.db
def test_owner_endpoints_require_owner_key(client: TestClient, auth: dict[str, str]) -> None:
    for path in ("/api/requests", "/api/revenue", "/api/meta"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers={"Authorization": "Bearer wrong-key"}).status_code == 401
        assert client.get(path, headers=auth).status_code == 200


@pytest.mark.db
def test_production_refuses_default_dev_owner_key(clean_db: str) -> None:
    settings = Settings(
        app_env="prod",
        database_url=clean_db,
        owner_access_key=DEFAULT_DEV_OWNER_KEY,
        reminder_poll_seconds=3600,
    )
    with TestClient(create_app(settings)) as prod_client:
        response = prod_client.get(
            "/api/requests", headers={"Authorization": f"Bearer {DEFAULT_DEV_OWNER_KEY}"}
        )
        assert response.status_code == 503
        assert "OWNER_ACCESS_KEY" in response.json()["error"]
        # Console webhook is disabled in production.
        blocked = prod_client.post("/api/webhooks/email/console", json=_console_payload())
        assert blocked.status_code == 404


# ---------------------------------------------------------------------------
# Step 3 golden scenarios through the full pipeline
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_all_golden_scenarios_end_to_end(client: TestClient) -> None:
    scenarios = load_scenarios()
    for scenario_id, scenario in scenarios.items():
        request = _run_scenario(client, scenario_id)
        expected = scenario.expected
        assert request["status"] == "pending_decision", scenario_id
        assert request["is_demo"] is True
        assert request["sender_mismatch"] is expected["sender_mismatch"], scenario_id
        if expected.get("sender_mismatch_detail_contains"):
            for part in expected["sender_mismatch_detail_contains"]:
                assert part in request["sender_mismatch_detail"], scenario_id
        if expected["requested_deadline"] is None:
            assert request["requested_deadline"] is None, scenario_id
        else:
            assert datetime.fromisoformat(
                request["requested_deadline"].replace("Z", "+00:00")
            ) == datetime.fromisoformat(expected["requested_deadline"].replace("Z", "+00:00"))
        assert request["rush_applied"] is expected["rush_fee_applies"], scenario_id
        assert request["has_manual_items"] is expected["has_manual_items"], scenario_id
        assert request["subtotal_cents"] == expected["subtotal_cents"], scenario_id
        assert request["rush_fee_cents"] == expected["rush_fee_cents"], scenario_id
        assert request["total_cents"] == expected["total_cents"], scenario_id
        for line, expected_item in zip(request["items"], expected["items"], strict=True):
            for field in (
                "description",
                "sku",
                "quantity",
                "in_scope",
                "pricing_status",
                "clause_ref",
                "unit_price_cents",
                "line_total_cents",
            ):
                assert line[field] == expected_item[field], (scenario_id, field)
        assert request["email_from"] and request["email_body"]
        assert request["clauses_cited"], "audit must cite contract clauses"
        for clause in request["clauses_cited"]:
            assert set(clause) >= {"ref", "heading", "category", "body"}


@pytest.mark.db
def test_rush_scenario_cites_clause_2_2_and_computes_charges(client: TestClient) -> None:
    request = _run_scenario(client, "rush_deadline")
    assert request["total_cents"] == 43750
    assert request["items"][0]["clause_ref"] == "2.2"
    assert [c["ref"] for c in request["clauses_cited"]] == ["2.2"]


@pytest.mark.db
def test_scenario_fixture_replay_is_idempotent(pipeline) -> None:
    first = pipeline.ingest_scenario("standard_add_on")
    assert first.status == "accepted" and first.request is not None
    second = pipeline.ingest_scenario("standard_add_on")
    assert second.status == "duplicate"
    assert second.inbound_email_id == first.inbound_email_id
    assert second.request is None
    assert any("Duplicate RFC Message-ID" in step for step in second.trace)
    assert _count(pipeline.settings.database_url, "inbound_emails") == 1
    assert _count(pipeline.settings.database_url, "scope_requests") == 1


@pytest.mark.db
def test_playground_fresh_runs_use_unique_message_ids(client: TestClient) -> None:
    first = _run_scenario(client, "standard_add_on")
    second = _run_scenario(client, "standard_add_on")
    assert first["id"] != second["id"]
    assert first["total_cents"] == second["total_cents"] == 35000


@pytest.mark.db
def test_custom_playground_email_works_and_flags_sender_mismatch(client: TestClient) -> None:
    response = client.post(
        PLAYGROUND,
        json={
            "email": {
                "from_name": "Someone Else",
                "from_email": "someone@elsewhere.example",
                "subject": "Landing page + mystery work",
                "body_text": "We need a landing page and also help editing our podcast.",
            }
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["scenario_id"] == "custom"
    request = data["request"]
    assert request["sender_mismatch"] is True
    assert request["total_cents"] == 35000
    assert request["has_manual_items"] is True
    assert any("MANUAL_PRICING_REQUIRED" in step for step in data["steps"])


# ---------------------------------------------------------------------------
# Step 2: dedupe before AI, filters, signed webhooks, rate limiting
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_duplicate_message_id_never_reaches_extractor(
    clean_db: str, settings: Settings, auth
) -> None:
    spy = CountingExtractor()
    app = create_app(settings, extractor=spy)
    with TestClient(app) as client:
        first = client.post("/api/webhooks/email/console", json=_console_payload())
        second = client.post("/api/webhooks/email/console", json=_console_payload())
        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["data"]["status"] == "accepted"
        assert second.json()["data"]["status"] == "duplicate"
        assert second.json()["data"]["request"] is None
        assert spy.calls == 1, "extractor must not run for a duplicate Message-ID"
        assert _count(clean_db, "inbound_emails") == 1
        assert _count(clean_db, "scope_requests") == 1
        # Exactly one revenue_log event (audit) exists.
        assert _count(clean_db, "revenue_log") == 1


@pytest.mark.db
def test_automated_emails_are_ignored_before_extraction(clean_db: str, settings: Settings) -> None:
    spy = CountingExtractor()
    app = create_app(settings, extractor=spy)
    with TestClient(app) as client:
        newsletter = client.post(
            "/api/webhooks/email/console",
            json=_console_payload(
                rfc_message_id="<newsletter-1@example.com>",
                **{"from": "Northstar Newsletter <newsletter@example.com>"},
            ),
        )
        assert newsletter.status_code == 200
        assert newsletter.json()["data"]["status"] == "ignored"
        auto = client.post(
            "/api/webhooks/email/console",
            json=_console_payload(
                rfc_message_id="<ooo-1@northstarcoffee.example>",
                subject="Out of Office: Re: landing page",
                headers={"Auto-Submitted": "auto-replied"},
            ),
        )
        assert auto.json()["data"]["status"] == "ignored"
        assert spy.calls == 0
        assert _count(clean_db, "scope_requests") == 0
        with psycopg.connect(clean_db) as conn:
            statuses = [
                row[0] for row in conn.execute("select filter_status from public.inbound_emails")
            ]
        assert statuses == ["ignored", "ignored"]


def _signed_request(body: dict, secret: str) -> tuple[bytes, dict[str, str]]:
    raw = json.dumps(body).encode("utf-8")
    ts = str(int(time.time()))
    signature = compute_signature(svix_id="msg_test_1", timestamp=ts, raw_body=raw, secret=secret)
    headers = {
        "svix-id": "msg_test_1",
        "svix-timestamp": ts,
        "svix-signature": f"v1,{signature}",
        "content-type": "application/json",
    }
    return raw, headers


@pytest.mark.db
def test_agentmail_webhook_requires_valid_signature_and_ingests(
    clean_db: str, settings: Settings
) -> None:
    secret = "whsec_" + base64.b64encode(b"agentmail-test-secret-key-32bytes!!").decode()
    cfg = settings.model_copy(
        update={"agentmail_webhook_secret": secret, "agentmail_inbox_id": "inbox_1"}
    )
    payload = {
        "type": "event",
        "event_type": "message.received",
        "event_id": "evt_1",
        "message": {
            "inbox_id": "inbox_1",
            "message_id": "<agentmail-webhook-1@agentmail.to>",
            "from_": ["Maya Lindqvist <maya@northstarcoffee.example>"],
            "to": ["studio@scope-to-revenue.example"],
            "subject": "Landing page for the partner event",
            "text": "Could you build a landing page by September 17 at 9:00 AM ET?",
            "timestamp": "2026-09-14T14:05:00Z",
        },
    }
    raw, headers = _signed_request(payload, secret)
    with TestClient(create_app(cfg)) as client:
        unsigned = client.post(
            "/api/webhooks/email/agentmail",
            content=raw,
            headers={"content-type": "application/json"},
        )
        assert unsigned.status_code == 401
        tampered = client.post(
            "/api/webhooks/email/agentmail",
            content=raw + b" ",
            headers=headers,
        )
        assert tampered.status_code == 401
        ok = client.post("/api/webhooks/email/agentmail", content=raw, headers=headers)
        assert ok.status_code == 200, ok.text
        result = ok.json()["data"]
        assert result["status"] == "accepted"
        request = result["request"]
        assert request["rush_fee_cents"] == 8750
        assert request["total_cents"] == 43750
        assert request["email_from"] == "maya@northstarcoffee.example"
        # Redelivery of the exact same signed payload is deduped before AI.
        replay = client.post("/api/webhooks/email/agentmail", content=raw, headers=headers)
        assert replay.json()["data"]["status"] == "duplicate"

        # Unsupported AgentMail events are acknowledged and ignored.
        other_raw, other_headers = _signed_request(
            {**payload, "event_type": "message.received.spam"}, secret
        )
        other = client.post(
            "/api/webhooks/email/agentmail", content=other_raw, headers=other_headers
        )
        assert other.json()["data"]["status"] == "ignored"

        # Missing configured secret fails closed with 503.
        with TestClient(create_app(settings)) as unconfigured:
            missing = unconfigured.post(
                "/api/webhooks/email/agentmail", content=raw, headers=headers
            )
            assert missing.status_code == 503


@pytest.mark.db
def test_resend_webhook_signed_with_inline_body(clean_db: str, settings: Settings) -> None:
    secret = "whsec_" + base64.b64encode(b"resend-test-secret-key-32bytes!!!").decode()
    cfg = settings.model_copy(update={"resend_webhook_secret": secret})
    payload = {
        "type": "email.received",
        "created_at": "2026-09-15T18:30:00Z",
        "data": {
            "email_id": "email_abc",
            "from": "maya@northstarcoffee.example",
            "to": ["studio@scope-to-revenue.example"],
            "subject": "Mailchimp setup",
            "message_id": "<resend-webhook-1@northstarcoffee.example>",
            "created_at": "2026-09-15T18:30:00Z",
            "text": "Could you set up Mailchimp for our launch?",
        },
    }
    raw, headers = _signed_request(payload, secret)
    with TestClient(create_app(cfg)) as client:
        response = client.post("/api/webhooks/email/resend", content=raw, headers=headers)
        assert response.status_code == 200, response.text
        request = response.json()["data"]["request"]
        assert request["total_cents"] == 45000
        assert request["items"][0]["sku"] == "MAILCHIMP-SETUP"
        assert request["sender_mismatch"] is False


@pytest.mark.db
def test_playground_rate_limit_returns_429_with_retry_after(
    clean_db: str, settings: Settings
) -> None:
    cfg = settings.model_copy(
        update={"playground_rate_limit": 2, "playground_rate_window_seconds": 60}
    )
    with TestClient(create_app(cfg)) as client:
        headers_a = {"X-Forwarded-For": "203.0.113.10"}
        headers_b = {"X-Forwarded-For": "203.0.113.20"}
        assert (
            client.post(
                PLAYGROUND, json={"scenario_id": "standard_add_on"}, headers=headers_a
            ).status_code
            == 200
        )
        assert (
            client.post(
                PLAYGROUND, json={"scenario_id": "standard_add_on"}, headers=headers_a
            ).status_code
            == 200
        )
        limited = client.post(
            PLAYGROUND, json={"scenario_id": "standard_add_on"}, headers=headers_a
        )
        assert limited.status_code == 429
        assert limited.json()["success"] is False
        assert int(limited.headers["Retry-After"]) >= 1
        # Other IPs have their own bucket.
        assert (
            client.post(
                PLAYGROUND, json={"scenario_id": "standard_add_on"}, headers=headers_b
            ).status_code
            == 200
        )


# ---------------------------------------------------------------------------
# Owner decisions, drafts, revenue ledger
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_quote_stages_draft_and_approval_tracks_revenue_without_double_counting(
    client: TestClient, auth: dict[str, str], clean_db: str
) -> None:
    request = _run_scenario(client, "rush_deadline")
    rid = request["id"]
    decision = client.post(
        f"/api/requests/{rid}/decision",
        headers=auth,
        json={"decision": "quote", "note": "Rush approved by owner."},
    )
    assert decision.status_code == 200, decision.text
    data = decision.json()["data"]
    staged = data["request"]
    assert staged["status"] == "draft_staged"
    assert staged["decision"] == "quote"
    assert staged["draft_subject"].startswith("Quote:")
    assert "1 x $350.00 = $350.00" in staged["draft_body"]
    assert (
        "Rush fee (25% - requested deadline is under 48 business hours): $87.50"
        in staged["draft_body"]
    )
    assert "Total: $437.50" in staged["draft_body"]
    assert "9:00 AM EDT" in staged["draft_body"]
    assert "Scope & Ledger Studio" in staged["draft_body"]
    assert staged["decided_by"] == "Studio Owner"
    assert staged["draft_staged_at"] is not None
    assert staged["reminder_due_at"] is not None
    # No provider send id: drafts are local-only.
    assert staged["draft_provider_id"] is None
    assert data["revenue"]["quoted_cents"] == 43750
    assert data["revenue"]["revenue_protected_cents"] == 43750

    # Client approves: quoted -> approved, protected stays the same (no double count).
    approved = client.post(
        f"/api/requests/{rid}/client-response", headers=auth, json={"response": "approved"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["data"]["status"] == "client_approved"
    revenue = client.get("/api/revenue", headers=auth).json()["data"]
    assert revenue["summary"]["quoted_cents"] == 0
    assert revenue["summary"]["approved_cents"] == 43750
    assert revenue["summary"]["revenue_protected_cents"] == 43750
    assert revenue["summary"]["protected_request_count"] == 1
    # Events are newest first; approval was logged with the full value.
    assert revenue["events"][0]["event_type"] == "client_approved"
    assert revenue["events"][0]["category"] == "approved"
    assert revenue["events"][0]["list_value_cents"] == 43750

    # Further decisions/responses are rejected.
    again = client.post(f"/api/requests/{rid}/decision", headers=auth, json={"decision": "absorb"})
    assert again.status_code == 409
    again_reply = client.post(
        f"/api/requests/{rid}/client-response", headers=auth, json={"response": "declined"}
    )
    assert again_reply.status_code == 409
    assert _count(clean_db, "revenue_log") == 3  # audited, decision_quote, client_approved


@pytest.mark.db
def test_decline_moves_quote_out_of_protected_revenue(
    client: TestClient, auth: dict[str, str]
) -> None:
    request = _run_scenario(client, "standard_add_on")
    rid = request["id"]
    quoted = client.post(f"/api/requests/{rid}/decision", headers=auth, json={"decision": "quote"})
    assert quoted.status_code == 200
    declined = client.post(
        f"/api/requests/{rid}/client-response", headers=auth, json={"response": "declined"}
    )
    assert declined.status_code == 200
    assert declined.json()["data"]["status"] == "client_declined"
    summary = client.get("/api/revenue", headers=auth).json()["data"]["summary"]
    assert summary["declined_cents"] == 35000
    assert summary["quoted_cents"] == 0
    assert summary["revenue_protected_cents"] == 0
    assert summary["protected_request_count"] == 0


@pytest.mark.db
def test_goodwill_logs_full_list_value_and_draft_never_sends(
    client: TestClient, auth: dict[str, str]
) -> None:
    request = _run_scenario(client, "mismatched_sender")
    rid = request["id"]
    assert request["sender_mismatch"] is True
    response = client.post(
        f"/api/requests/{rid}/decision", headers=auth, json={"decision": "absorb"}
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    staged = data["request"]
    assert staged["status"] == "draft_staged"
    assert staged["decision"] == "absorb"
    assert "goodwill" in staged["draft_body"].lower()
    assert "$350.00" in staged["draft_body"]
    assert staged["draft_subject"].startswith("Re:")
    assert staged["draft_provider_id"] is None
    assert staged["reminder_due_at"] is None
    assert data["revenue"]["absorbed_goodwill_cents"] == 35000
    assert data["revenue"]["quoted_cents"] == 0
    assert data["revenue"]["revenue_protected_cents"] == 35000
    assert data["revenue"]["protected_request_count"] == 1

    revenue = client.get("/api/revenue", headers=auth).json()["data"]
    goodwill_event = revenue["events"][0]
    assert goodwill_event["event_type"] == "decision_absorb"
    assert goodwill_event["category"] == "absorbed_goodwill"
    assert goodwill_event["list_value_cents"] == 35000
    assert goodwill_event["quoted_cents"] == 0

    # Absorbed requests do not enter the client-approval flow.
    reply = client.post(
        f"/api/requests/{rid}/client-response", headers=auth, json={"response": "approved"}
    )
    assert reply.status_code == 409


@pytest.mark.db
def test_park_logs_full_list_value(client: TestClient, auth: dict[str, str]) -> None:
    request = _run_scenario(client, "standard_add_on")
    rid = request["id"]
    response = client.post(
        f"/api/requests/{rid}/decision",
        headers=auth,
        json={"decision": "park", "note": "Revisit in October."},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    staged = data["request"]
    assert staged["decision"] == "park"
    assert "park this for next month" in staged["draft_body"]
    assert "$350.00" in staged["draft_body"]
    assert data["revenue"]["parked_cents"] == 35000
    assert data["revenue"]["revenue_protected_cents"] == 35000
    assert data["revenue"]["protected_request_count"] == 1
    event = client.get("/api/revenue", headers=auth).json()["data"]["events"][0]
    assert event["category"] == "parked"
    assert event["list_value_cents"] == 35000
    assert event["metadata"]["note"] == "Revisit in October."


@pytest.mark.db
def test_manual_pricing_required_before_decision_and_then_logged(
    client: TestClient, auth: dict[str, str], clean_db: str
) -> None:
    request = _run_scenario(client, "unlisted_request")
    rid = request["id"]
    assert request["total_cents"] == 0
    assert request["has_manual_items"] is True
    included_item = next(i for i in request["items"] if i["pricing_status"] == "included")
    manual_item = next(
        i for i in request["items"] if i["pricing_status"] == "manual_pricing_required"
    )
    assert included_item["line_total_cents"] is None
    assert manual_item["unit_price_cents"] is None

    # Client replies are not allowed before a decision.
    early = client.post(
        f"/api/requests/{rid}/client-response", headers=auth, json={"response": "approved"}
    )
    assert early.status_code == 409

    blocked = client.post(f"/api/requests/{rid}/decision", headers=auth, json={"decision": "quote"})
    assert blocked.status_code == 422
    error = blocked.json()
    assert error["success"] is False
    assert error["meta"]["item_ids"] == [manual_item["id"]]
    assert _count(clean_db, "scope_requests") == 1  # nothing changed

    unknown = client.post(
        f"/api/requests/{rid}/decision",
        headers=auth,
        json={"decision": "quote", "manual_prices": {str(UUID(int=1)): 5000}},
    )
    assert unknown.status_code == 400

    wrong_item = client.post(
        f"/api/requests/{rid}/decision",
        headers=auth,
        json={"decision": "quote", "manual_prices": {included_item["id"]: 5000}},
    )
    assert wrong_item.status_code == 400

    covered = client.post(
        f"/api/requests/{rid}/decision",
        headers=auth,
        json={
            "decision": "absorb",
            "manual_prices": {manual_item["id"]: 60000},
            "note": "Goodwill for the podcast launch.",
        },
    )
    assert covered.status_code == 200, covered.text
    data = covered.json()["data"]
    staged = data["request"]
    assert staged["subtotal_cents"] == 60000
    assert staged["rush_fee_cents"] == 0
    assert staged["total_cents"] == 60000
    assert staged["has_manual_items"] is False
    by_id = {item["id"]: item for item in staged["items"]}
    assert by_id[manual_item["id"]]["pricing_status"] == "manual_priced"
    assert by_id[manual_item["id"]]["unit_price_cents"] == 60000
    assert by_id[manual_item["id"]]["line_total_cents"] == 60000
    assert by_id[included_item["id"]]["pricing_status"] == "included"
    assert "Podcast episode edit and RSS setup: 1 x $600.00 = $600.00" in staged["draft_body"]
    assert data["revenue"]["absorbed_goodwill_cents"] == 60000
    event = client.get("/api/revenue", headers=auth).json()["data"]["events"][0]
    assert event["list_value_cents"] == 60000
    assert event["metadata"]["manual_prices"] == {manual_item["id"]: 60000}


@pytest.mark.db
def test_decision_validation_and_missing_request(client: TestClient, auth: dict[str, str]) -> None:
    request = _run_scenario(client, "standard_add_on")
    rid = request["id"]
    assert (
        client.post(
            f"/api/requests/{rid}/decision", headers=auth, json={"decision": "send_now"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/requests/{rid}/decision",
            headers=auth,
            json={"decision": "quote", "manual_prices": {"x": -5}},
        ).status_code
        == 422
    )
    assert (
        client.post(
            f"/api/requests/{UUID(int=99)}/decision", headers=auth, json={"decision": "quote"}
        ).status_code
        == 404
    )
    assert client.get(f"/api/requests/{UUID(int=99)}", headers=auth).status_code == 404
    assert client.get("/api/requests/not-a-uuid", headers=auth).status_code == 404
    assert (
        client.post(f"/api/requests/{rid}/decision", json={"decision": "quote"}).status_code == 401
    )


# ---------------------------------------------------------------------------
# 48-hour follow-up reminders
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_follow_up_is_staged_only_when_due_and_only_once(repo: Repository, pipeline) -> None:
    result = pipeline.ingest_scenario("standard_add_on")
    assert result.request is not None
    rid = result.request.id
    quoted = repo.stage_decision(rid, decision="quote", actor="Owner", reminder_delay_seconds=3600)
    assert quoted.reminder_due_at is not None
    # Not due yet: dispatch does nothing.
    assert repo.dispatch_due_reminders() == []
    assert repo.get_request_view(rid).reminder_sent_at is None

    # Force the due time into the past, then dispatch.
    with psycopg.connect(repo._url) as conn:
        conn.execute(
            "update public.scope_requests set reminder_due_at = now() - interval '1 minute' where id = %s",
            (rid,),
        )
        conn.commit()
    outcomes = repo.dispatch_due_reminders()
    assert len(outcomes) == 1 and outcomes[0].reminded is True
    view = outcomes[0].request
    assert view is not None
    assert view.status == "draft_staged"
    assert view.reminder_sent_at is not None
    assert view.draft_subject.startswith("Following up:")
    assert "$350.00" in view.draft_body
    # Second dispatch is a no-op (idempotent).
    assert repo.dispatch_due_reminders() == []
    # Revenue still counts the quote once; reminder event is not value-bearing.
    tracker = repo.get_revenue_tracker()
    assert tracker.summary.quoted_cents == 35000
    assert tracker.summary.revenue_protected_cents == 35000
    reminder_events = [e for e in tracker.events if e.event_type == "reminder_sent"]
    assert len(reminder_events) == 1 and reminder_events[0].category is None


@pytest.mark.db
def test_reminder_api_force_and_absorb_skip(client: TestClient, auth: dict[str, str]) -> None:
    quote_req = _run_scenario(client, "standard_add_on")
    absorb_req = _run_scenario(client, "standard_add_on")
    pending = _run_scenario(client, "standard_add_on")

    assert (
        client.post(
            f"/api/requests/{quote_req['id']}/decision", headers=auth, json={"decision": "quote"}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/requests/{absorb_req['id']}/decision", headers=auth, json={"decision": "absorb"}
        ).status_code
        == 200
    )

    # Forced follow-up is staged immediately for the open quote.
    first = client.post(f"/api/requests/{quote_req['id']}/reminder", headers=auth).json()["data"]
    assert first["reminded"] is True and first["reminder_sent_at"] is not None
    view = client.get(f"/api/requests/{quote_req['id']}", headers=auth).json()["data"]
    assert view["draft_subject"].startswith("Following up:")
    assert view["reminder_sent_at"] is not None
    second = client.post(f"/api/requests/{quote_req['id']}/reminder", headers=auth).json()["data"]
    assert second["reminded"] is False and "already staged" in second["reason"]

    # Not open quote -> skipped.
    skipped = client.post(f"/api/requests/{absorb_req['id']}/reminder", headers=auth).json()["data"]
    assert skipped["reminded"] is False
    pending_res = client.post(f"/api/requests/{pending['id']}/reminder", headers=auth).json()[
        "data"
    ]
    assert pending_res["reminded"] is False

    # Dispatch endpoint reports zero because reminder_delay is 48h by default.
    dispatched = client.post("/api/reminders/dispatch", headers=auth).json()["data"]
    assert dispatched["reminded"] == 0


@pytest.mark.db
def test_dispatch_endpoint_stages_due_reminders(clean_db: str, settings: Settings, auth) -> None:
    cfg = settings.model_copy(update={"reminder_delay_seconds": 0})
    with TestClient(create_app(cfg)) as client:
        req = _run_scenario(client, "standard_add_on")
        client.post(f"/api/requests/{req['id']}/decision", headers=auth, json={"decision": "quote"})
        dispatched = client.post("/api/reminders/dispatch", headers=auth).json()["data"]
        assert dispatched["reminded"] == 1
        assert dispatched["request_ids"] == [req["id"]]
        view = client.get(f"/api/requests/{req['id']}", headers=auth).json()["data"]
        assert view["draft_subject"].startswith("Following up:")
        assert client.post("/api/reminders/dispatch", headers=auth).json()["data"]["reminded"] == 0


# ---------------------------------------------------------------------------
# Demo reset
# ---------------------------------------------------------------------------
@pytest.mark.db
def test_reset_demo_clears_requests_and_ledger_but_keeps_seed(
    client: TestClient, auth: dict[str, str], clean_db: str
) -> None:
    req = _run_scenario(client, "standard_add_on")
    client.post(f"/api/requests/{req['id']}/decision", headers=auth, json={"decision": "quote"})
    assert _count(clean_db, "scope_requests") == 1

    deleted = client.post("/api/admin/reset-demo", headers=auth).json()["data"]
    assert deleted == {"reset": True, "deleted_requests": 1}
    for table in ("scope_requests", "scope_request_items", "inbound_emails", "revenue_log"):
        assert _count(clean_db, table) == 0, table
    assert client.get("/api/requests", headers=auth).json()["data"] == []
    summary = client.get("/api/revenue", headers=auth).json()["data"]["summary"]
    assert summary["revenue_protected_cents"] == 0
    # Seed remains intact.
    with psycopg.connect(clean_db) as conn:
        assert conn.execute("select count(*) from public.clients where is_demo").fetchone()[0] == 1
        assert conn.execute("select count(*) from public.rate_card_items").fetchone()[0] == 2
        assert conn.execute("select count(*) from public.contract_clauses").fetchone()[0] == 5
