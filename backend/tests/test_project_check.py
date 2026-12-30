"""Unit tests for the standalone live-stack monitor in scripts/project_check.py."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import urllib.error
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_PATH = REPO_ROOT / "scripts" / "project_check.py"


def _load_project_check() -> Any:
    spec = importlib.util.spec_from_file_location("project_check", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


project_check = _load_project_check()
CheckResult = project_check.CheckResult
HttpResponse = project_check.HttpResponse


def _response(status: int = 200, body: str = "", headers: dict[str, str] | None = None) -> Any:
    return HttpResponse(status=status, body=body, headers=headers or {})


def _json_response(payload: dict[str, Any], status: int = 200, headers: dict[str, str] | None = None) -> Any:
    return _response(status=status, body=json.dumps(payload), headers=headers)


def _ok_results() -> list[Any]:
    return [
        CheckResult(name="Vercel home page", ok=True, detail="200", duration_ms=10),
        CheckResult(name="Render API + Supabase DB", ok=True, detail="ok", duration_ms=20),
    ]


# ---------------------------------------------------------------------------
# Report formatting
# ---------------------------------------------------------------------------


def test_build_report_all_ok_has_clear_ok_subject_and_body() -> None:
    subject, text_body, html_body = project_check.build_report(
        _ok_results(), checked_at="2026-12-30 06:00 UTC"
    )

    assert "All systems OK" in subject
    assert "all systems OK" in text_body
    assert "[OK  ] Vercel home page" in text_body
    assert "First things to check" not in text_body
    assert "First things to check" not in html_body
    assert "Vercel home page" in html_body
    assert "2026-12-30 06:00 UTC" in html_body


def test_build_report_failure_says_what_failed_and_escapes_detail_html() -> None:
    results = [
        CheckResult(name="Vercel home page", ok=True, detail="200", duration_ms=10),
        CheckResult(
            name="Render API + Supabase DB",
            ok=False,
            detail="status=degraded · <script>alert(1)</script>",
            duration_ms=20,
        ),
    ]

    subject, text_body, html_body = project_check.build_report(
        results, checked_at="2026-12-30 06:00 UTC"
    )

    assert "ACTION NEEDED" in subject
    assert "1 check failing" in subject
    assert "1 of 2 checks failing" in text_body
    assert "[FAIL] Render API + Supabase DB — status=degraded" in text_body
    assert "First things to check" in text_body
    assert "<script>alert(1)</script>" not in html_body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body


def test_overall_ok_requires_every_check_to_pass() -> None:
    assert project_check.overall_ok(_ok_results()) is True
    mixed = [*_ok_results(), CheckResult(name="Broken", ok=False, detail="HTTP 503")]
    assert project_check.overall_ok(mixed) is False


# ---------------------------------------------------------------------------
# HTTP retries
# ---------------------------------------------------------------------------


def test_http_request_retries_503_with_configured_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}
    sleeps: list[float] = []

    class FakeResponse:
        status = 200

        def __init__(self) -> None:
            self.headers = {"Content-Type": "application/json"}

        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b'{"ok": true}'

    def fake_urlopen(request: Any, timeout: float) -> Any:
        calls["count"] += 1
        if calls["count"] <= 2:
            raise urllib.error.HTTPError(
                request.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"starting")
            )
        return FakeResponse()

    monkeypatch.setattr(project_check.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(project_check.time, "sleep", sleeps.append)

    response = project_check.http_request(
        "https://example.test/api/health", retries=2, retry_delay=15
    )

    assert response.status == 200
    assert calls["count"] == 3
    assert sleeps == [15, 15]


def test_http_request_does_not_retry_non_transient_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}

    def fake_urlopen(request: Any, timeout: float) -> Any:
        calls["count"] += 1
        raise urllib.error.HTTPError(
            request.full_url, 404, "Not Found", {}, io.BytesIO(b"missing")
        )

    monkeypatch.setattr(project_check.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(project_check.time, "sleep", lambda seconds: None)

    response = project_check.http_request(
        "https://example.test/missing", retries=3, retry_delay=15
    )

    assert response.status == 404
    assert calls["count"] == 1


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------


def test_api_health_retries_generously_for_render_free_tier_cold_starts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return _json_response({"success": True, "data": {"status": "ok"}})

    monkeypatch.setattr(project_check, "http_request", fake_request)

    ok, _ = project_check.ProjectChecker()._check_api_health()

    assert ok is True
    assert captured["retries"] >= 5
    assert captured["retry_delay"] >= 10


def test_api_health_fails_when_supabase_ping_is_degraded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response(
            {"success": True, "data": {"status": "degraded", "environment": "prod"}}
        ),
    )

    ok, detail = project_check.ProjectChecker()._check_api_health()

    assert ok is False
    assert "degraded" in detail
    assert "Supabase" in detail


def test_api_health_reports_stack_modes_when_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response(
            {
                "success": True,
                "data": {
                    "status": "ok",
                    "environment": "prod",
                    "email_provider": "console",
                    "llm_enabled": False,
                    "dbos_enabled": False,
                },
            }
        ),
    )

    ok, detail = project_check.ProjectChecker()._check_api_health()

    assert ok is True
    assert "env=prod" in detail
    assert "email=console" in detail
    assert "llm=off" in detail


def test_demo_entry_requires_signed_demo_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response(
            {"success": True},
            headers={"set-cookie": "str_owner_session=demo.123.sig; Path=/; HttpOnly"},
        ),
    )
    checker = project_check.ProjectChecker()

    ok, _ = checker._check_demo_entry()

    assert ok is True
    assert checker.demo_cookie == "str_owner_session=demo.123.sig"


def test_demo_entry_fails_without_demo_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response({"success": True}, headers={"set-cookie": "other=1"}),
    )
    checker = project_check.ProjectChecker()

    ok, detail = checker._check_demo_entry()

    assert ok is False
    assert "cookie" in detail
    assert checker.demo_cookie is None


def test_queue_and_meta_report_missing_demo_cookie_without_http_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_if_called(url: str, **kwargs: Any) -> Any:
        raise AssertionError("http_request must not run without a visitor cookie")

    monkeypatch.setattr(project_check, "http_request", fail_if_called)
    checker = project_check.ProjectChecker()

    for check in (checker._check_queue, checker._check_meta):
        ok, detail = check()
        assert ok is False
        assert "demo entry failed" in detail


def test_queue_reads_requests_through_vercel(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def fake_request(url: str, **kwargs: Any) -> Any:
        seen["url"] = url
        seen["headers"] = kwargs.get("headers")
        return _json_response({"success": True, "data": [{"id": 1}, {"id": 2}]})

    monkeypatch.setattr(project_check, "http_request", fake_request)
    checker = project_check.ProjectChecker()
    checker.demo_cookie = "str_owner_session=demo.123.sig"

    ok, detail = checker._check_queue()

    assert ok is True
    assert "2 request(s)" in detail
    assert seen["url"].endswith("/api/web/requests?status=all")
    assert seen["headers"] == {"Cookie": "str_owner_session=demo.123.sig"}


def test_meta_fails_if_draft_only_is_not_true(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response({"success": True, "data": {"draft_only": False}}),
    )
    checker = project_check.ProjectChecker()
    checker.demo_cookie = "str_owner_session=demo.123.sig"

    ok, detail = checker._check_meta()

    assert ok is False
    assert "draft_only" in detail


def test_github_check_fails_when_repo_is_private(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response({"visibility": "private"}),
    )

    ok, detail = project_check.ProjectChecker()._check_github()

    assert ok is False
    assert "private" in detail


def test_github_check_fails_when_homepage_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        project_check,
        "http_request",
        lambda url, **kwargs: _json_response({"visibility": "public", "homepage": ""}),
    )

    ok, detail = project_check.ProjectChecker()._check_github()

    assert ok is False
    assert "homepage" in detail


def test_github_check_requires_readme_live_link(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_request(url: str, **kwargs: Any) -> Any:
        if "api.github.com" in url:
            return _json_response(
                {"visibility": "public", "homepage": "https://scope-to-revenue.vercel.app"}
            )
        return _response(status=200, body="# README without the live site")

    monkeypatch.setattr(project_check, "http_request", fake_request)

    ok, detail = project_check.ProjectChecker()._check_github()

    assert ok is False
    assert "README" in detail


def test_run_catches_check_exceptions_and_keeps_going(monkeypatch: pytest.MonkeyPatch) -> None:
    checker = project_check.ProjectChecker()
    for method_name in (
        "_check_home",
        "_check_playground",
        "_check_login",
        "_check_api_health",
        "_check_scenarios",
        "_check_demo_entry",
        "_check_queue",
        "_check_meta",
        "_check_github",
    ):
        monkeypatch.setattr(checker, method_name, lambda: (True, "ok"))
    monkeypatch.setattr(checker, "_check_home", lambda: (_ for _ in ()).throw(RuntimeError("boom")))

    results = checker.run()

    assert len(results) == 9
    assert results[0].ok is False
    assert "boom" in results[0].detail
    assert all(result.ok for result in results[1:])


# ---------------------------------------------------------------------------
# Email configuration and delivery
# ---------------------------------------------------------------------------


def test_email_config_prefers_resend_and_defaults_to_owner_recipient() -> None:
    kind, config = project_check.resolve_email_config({"RESEND_API_KEY": "re_test"})

    assert kind == "resend"
    assert config["to"] == "deeppimpale11@gmail.com"
    assert config["from"] == project_check.DEFAULT_RESEND_FROM
    assert config["api_key"] == "re_test"


def test_email_config_supports_smtp_and_overrides() -> None:
    kind, config = project_check.resolve_email_config(
        {
            "SMTP_USER": "monitor@gmail.com",
            "SMTP_PASS": "app-password",
            "ALERT_TO_EMAIL": "other@example.com",
            "ALERT_FROM_EMAIL": "Monitor <monitor@gmail.com>",
        }
    )

    assert kind == "smtp"
    assert config["host"] == "smtp.gmail.com"
    assert config["port"] == 587
    assert config["to"] == "other@example.com"
    assert config["from"] == "Monitor <monitor@gmail.com>"


def test_send_email_without_credentials_raises_clear_error() -> None:
    with pytest.raises(RuntimeError, match="Email delivery is not configured"):
        project_check.send_email("subject", "text", "<p>html</p>", env={})


def test_send_email_posts_resend_payload_to_owner_recipient(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    class FakeResponse:
        def __enter__(self) -> FakeResponse:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def fake_urlopen(request: Any, timeout: float) -> FakeResponse:
        captured["url"] = request.full_url
        captured["auth"] = request.get_header("Authorization")
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        return FakeResponse()

    monkeypatch.setattr(project_check.urllib.request, "urlopen", fake_urlopen)

    kind = project_check.send_email(
        "Subject line",
        "Plain body",
        "<p>HTML body</p>",
        env={"RESEND_API_KEY": "re_test_key"},
    )

    assert kind == "resend"
    assert captured["url"] == "https://api.resend.com/emails"
    assert captured["auth"] == "Bearer re_test_key"
    assert captured["payload"]["to"] == ["deeppimpale11@gmail.com"]
    assert captured["payload"]["subject"] == "Subject line"
    assert captured["payload"]["text"] == "Plain body"
    assert captured["payload"]["html"] == "<p>HTML body</p>"


def test_send_email_dispatches_to_smtp_when_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_smtp(config: Any, subject: str, text_body: str, html_body: str) -> None:
        captured.update(config=config, subject=subject, text=text_body, html=html_body)

    monkeypatch.setattr(project_check, "send_via_smtp", fake_smtp)

    kind = project_check.send_email(
        "Subject",
        "Text",
        "<p>HTML</p>",
        env={"SMTP_USER": "monitor@gmail.com", "SMTP_PASS": "pw"},
    )

    assert kind == "smtp"
    assert captured["config"]["to"] == "deeppimpale11@gmail.com"
    assert captured["subject"] == "Subject"


# ---------------------------------------------------------------------------
# CLI main
# ---------------------------------------------------------------------------


def _fake_results(failing: bool = False) -> list[Any]:
    results = _ok_results()
    if failing:
        results.append(
            CheckResult(name="Vercel Playground page", ok=False, detail="HTTP 503", duration_ms=5)
        )
    return results


def test_main_emails_ok_report_and_writes_status_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: dict[str, Any] = {}
    monkeypatch.setattr(project_check.ProjectChecker, "run", lambda self: _fake_results(False))

    def fake_send(subject: str, text_body: str, html_body: str) -> str:
        sent.update(subject=subject, text=text_body, html=html_body)
        return "resend"

    monkeypatch.setattr(project_check, "send_email", fake_send)
    status_file = tmp_path / "status.json"

    exit_code = project_check.main(["--status-file", str(status_file)])

    assert exit_code == 0
    assert "All systems OK" in sent["subject"]
    status = json.loads(status_file.read_text(encoding="utf-8"))
    assert status["ok"] is True
    assert status["headline"] == "Scope & Revenue: all systems OK"
    assert len(status["checks"]) == 2


def test_main_emails_failure_report_and_returns_nonzero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    sent: dict[str, Any] = {}
    monkeypatch.setattr(project_check.ProjectChecker, "run", lambda self: _fake_results(True))

    def fake_send(subject: str, text_body: str, html_body: str) -> str:
        sent.update(subject=subject, text=text_body, html=html_body)
        return "resend"

    monkeypatch.setattr(project_check, "send_email", fake_send)
    status_file = tmp_path / "status.json"

    exit_code = project_check.main(["--status-file", str(status_file)])

    assert exit_code == 1
    assert "ACTION NEEDED" in sent["subject"]
    assert "Vercel Playground page" in sent["text"]
    status = json.loads(status_file.read_text(encoding="utf-8"))
    assert status["ok"] is False
    assert "1 of 3 checks failing" in status["headline"]


def test_main_dry_run_never_sends_email(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_check.ProjectChecker, "run", lambda self: _fake_results(False))

    def fail_send(*args: Any) -> str:
        raise AssertionError("dry run must not send email")

    monkeypatch.setattr(project_check, "send_email", fail_send)

    assert project_check.main(["--dry-run"]) == 0


def test_main_reports_email_delivery_failure_nonzero(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(project_check.ProjectChecker, "run", lambda self: _fake_results(False))

    def broken_send(*args: Any) -> str:
        raise RuntimeError("Resend API error 401: invalid key")

    monkeypatch.setattr(project_check, "send_email", broken_send)

    assert project_check.main([]) == 1
