#!/usr/bin/env python3
"""Check that Scope & Revenue's live stack is healthy and email a report.

Covers the full proof-of-work path:
  - Vercel pages (home, playground, owner demo entry)
  - Render API + Supabase DB ping (/api/health)
  - Vercel -> Render proxy (scenarios, demo session, owner queue, meta)
  - GitHub repository visibility and README live link

Uses only the Python standard library so GitHub Actions needs no install step.

Email delivery (choose one):
  - Resend: set RESEND_API_KEY (optional ALERT_FROM_EMAIL)
  - SMTP:   set SMTP_USER + SMTP_PASS (optional SMTP_HOST, SMTP_PORT, ALERT_FROM_EMAIL)
Recipient defaults to deeppimpale11@gmail.com (override with ALERT_TO_EMAIL).
"""

from __future__ import annotations

import argparse
import contextlib
import html
import json
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any

DEFAULT_WEB_URL = "https://scope-to-revenue.vercel.app"
DEFAULT_API_URL = "https://scope-to-revenue-api.onrender.com"
DEFAULT_GITHUB_REPO = "dsp0205/scope-to-revenue"
DEFAULT_RECIPIENT = "deeppimpale11@gmail.com"
DEFAULT_RESEND_FROM = "Scope & Revenue Monitor <onboarding@resend.dev>"
DEFAULT_SMTP_HOST = "smtp.gmail.com"
DEFAULT_SMTP_PORT = 587
USER_AGENT = "scope-to-revenue-project-check/1.0"


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    duration_ms: int = 0


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: str
    headers: dict[str, str]


def http_request(
    url: str,
    *,
    method: str = "GET",
    headers: Mapping[str, str] | None = None,
    json_body: Mapping[str, Any] | None = None,
    timeout: float = 30,
    retries: int = 0,
    retry_delay: float = 5,
) -> HttpResponse:
    request_headers = {"User-Agent": USER_AGENT, "Accept": "application/json, text/html;q=0.9"}
    if headers:
        request_headers.update(headers)
    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        request_headers.setdefault("Content-Type", "application/json")

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                body = response.read().decode("utf-8", errors="replace")
                response_headers = {k.lower(): v for k, v in response.headers.items()}
                return HttpResponse(status=response.status, body=body, headers=response_headers)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")
            response_headers = {k.lower(): v for k, v in exc.headers.items()}
            if attempt < retries and exc.code in {429, 502, 503, 504}:
                last_error = exc
                time.sleep(retry_delay)
                continue
            return HttpResponse(status=exc.code, body=body, headers=response_headers)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(retry_delay)
                continue
    raise RuntimeError(f"request failed for {url}: {last_error}")


def parse_json(response: HttpResponse) -> dict[str, Any] | None:
    try:
        payload = json.loads(response.body)
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


class ProjectChecker:
    def __init__(
        self,
        web_url: str = DEFAULT_WEB_URL,
        api_url: str = DEFAULT_API_URL,
        github_repo: str = DEFAULT_GITHUB_REPO,
    ) -> None:
        self.web_url = web_url.rstrip("/")
        self.api_url = api_url.rstrip("/")
        self.github_repo = github_repo
        self.demo_cookie: str | None = None

    def _run(self, name: str, check: Callable[[], tuple[bool, str]]) -> CheckResult:
        started = time.monotonic()
        try:
            ok, detail = check()
        except Exception as exc:  # noqa: BLE001 - report any checker failure as a failed check
            ok, detail = False, f"error: {exc}"
        duration_ms = int((time.monotonic() - started) * 1000)
        return CheckResult(name=name, ok=ok, detail=detail, duration_ms=duration_ms)

    def run(self) -> list[CheckResult]:
        return [
            self._run("Vercel home page", self._check_home),
            self._run("Vercel Playground page", self._check_playground),
            self._run("Vercel owner demo page", self._check_login),
            self._run("Render API + Supabase DB", self._check_api_health),
            self._run("Vercel -> Render scenarios API", self._check_scenarios),
            self._run("Visitor demo entry", self._check_demo_entry),
            self._run("Owner queue + Supabase read", self._check_queue),
            self._run("Vercel -> Render owner key check", self._check_meta),
            self._run("GitHub repo + README", self._check_github),
        ]

    def _check_home(self) -> tuple[bool, str]:
        response = http_request(f"{self.web_url}/", timeout=30)
        if response.status != 200:
            return False, f"HTTP {response.status}"
        markers = [
            "Scope &amp; Revenue",
            "Built by",
            "github.com/dsp0205/scope-to-revenue",
            "linkedin.com/in/deep-pimpale-15616a218",
        ]
        missing = [marker for marker in markers if marker not in response.body]
        if missing:
            return False, f"page missing expected content: {', '.join(missing)}"
        return True, "200 · hero, repo and LinkedIn links present"

    def _check_playground(self) -> tuple[bool, str]:
        response = http_request(f"{self.web_url}/playground", timeout=30)
        if response.status != 200:
            return False, f"HTTP {response.status}"
        missing = [
            marker
            for marker in ("Sample emails", "Check this request")
            if marker not in response.body
        ]
        if missing:
            return False, f"page missing expected content: {', '.join(missing)}"
        return True, "200 · guided demo renders"

    def _check_login(self) -> tuple[bool, str]:
        response = http_request(f"{self.web_url}/login", timeout=30)
        if response.status != 200:
            return False, f"HTTP {response.status}"
        if "Open the owner demo — no key needed" not in response.body:
            return False, "one-click visitor entry is missing from /login"
        return True, "200 · one-click visitor entry present"

    def _check_api_health(self) -> tuple[bool, str]:
        # Render's free tier returns 503 while waking from idle; retry for up to
        # ~75 seconds before treating the service as actually down.
        response = http_request(
            f"{self.api_url}/api/health",
            timeout=60,
            retries=5,
            retry_delay=15,
        )
        if response.status != 200:
            return False, f"HTTP {response.status}"
        payload = parse_json(response)
        if not payload or not payload.get("success"):
            return False, "unexpected /api/health response"
        data = payload.get("data") or {}
        status = data.get("status")
        if status != "ok":
            return False, f"status={status} · Supabase DB ping failed"
        detail = (
            f"ok · env={data.get('environment')} · email={data.get('email_provider')} · "
            f"llm={'on' if data.get('llm_enabled') else 'off'} · "
            f"dbos={'on' if data.get('dbos_enabled') else 'off'}"
        )
        return True, detail

    def _check_scenarios(self) -> tuple[bool, str]:
        response = http_request(f"{self.web_url}/api/web/scenarios", timeout=90, retries=1)
        if response.status != 200:
            return False, f"HTTP {response.status}"
        payload = parse_json(response)
        if not payload or not payload.get("success"):
            return False, "unexpected scenarios response"
        scenarios = payload.get("data")
        if not isinstance(scenarios, list) or not scenarios:
            return False, "scenarios list is empty"
        return True, f"{len(scenarios)} sample emails returned through Vercel -> Render"

    def _check_demo_entry(self) -> tuple[bool, str]:
        response = http_request(
            f"{self.web_url}/api/auth/demo",
            method="POST",
            json_body={},
            timeout=30,
        )
        if response.status != 200:
            return False, f"HTTP {response.status}"
        payload = parse_json(response)
        cookie_header = response.headers.get("set-cookie", "")
        cookie = cookie_header.split(";", 1)[0] if cookie_header else ""
        if not (payload and payload.get("success")) or not cookie.startswith("str_owner_session=demo."):
            return False, "visitor session cookie was not issued"
        self.demo_cookie = cookie
        return True, "200 · signed visitor session cookie issued"

    def _check_queue(self) -> tuple[bool, str]:
        if not self.demo_cookie:
            return False, "visitor session cookie missing (demo entry failed)"
        response = http_request(
            f"{self.web_url}/api/web/requests?status=all",
            headers={"Cookie": self.demo_cookie},
            timeout=90,
            retries=1,
        )
        if response.status != 200:
            return False, f"HTTP {response.status}"
        payload = parse_json(response)
        if not payload or not payload.get("success"):
            return False, "queue API did not return success"
        requests = payload.get("data")
        if not isinstance(requests, list):
            return False, "queue API returned an unexpected shape"
        return True, f"200 · {len(requests)} request(s) readable across Vercel -> Render -> Supabase"

    def _check_meta(self) -> tuple[bool, str]:
        if not self.demo_cookie:
            return False, "visitor session cookie missing (demo entry failed)"
        response = http_request(
            f"{self.web_url}/api/web/meta",
            headers={"Cookie": self.demo_cookie},
            timeout=60,
            retries=1,
        )
        if response.status != 200:
            return False, f"HTTP {response.status}"
        payload = parse_json(response)
        data = payload.get("data") if payload else None
        if not payload or not payload.get("success") or not isinstance(data, dict):
            return False, "meta API did not return success"
        if data.get("draft_only") is not True:
            return False, "meta API missing draft_only=true"
        return True, "200 · backend owner key accepted, draft_only=true"

    def _check_github(self) -> tuple[bool, str]:
        response = http_request(
            f"https://api.github.com/repos/{self.github_repo}",
            headers={"Accept": "application/vnd.github+json"},
            timeout=30,
        )
        if response.status != 200:
            return False, f"GitHub API HTTP {response.status}"
        repo = parse_json(response)
        if not repo:
            return False, "unexpected GitHub API response"
        if repo.get("visibility") != "public":
            return False, f"repository visibility is {repo.get('visibility')!r} (recruiters cannot open it)"
        homepage = str(repo.get("homepage") or "")
        if "scope-to-revenue.vercel.app" not in homepage:
            return False, "GitHub repo homepage does not point to the live site"
        readme = http_request(
            f"https://raw.githubusercontent.com/{self.github_repo}/main/README.md",
            timeout=30,
        )
        if readme.status != 200 or "scope-to-revenue.vercel.app" not in readme.body:
            return False, "README does not link to the live site"
        return True, "public · homepage set · README links live demo"


def overall_ok(results: list[CheckResult]) -> bool:
    return all(result.ok for result in results)


def build_report(
    results: list[CheckResult],
    *,
    checked_at: str,
    web_url: str = DEFAULT_WEB_URL,
    api_url: str = DEFAULT_API_URL,
    github_repo: str = DEFAULT_GITHUB_REPO,
) -> tuple[str, str, str]:
    ok = overall_ok(results)
    failed = [result for result in results if not result.ok]
    if ok:
        subject = f"[Scope & Revenue] ✅ All systems OK — {checked_at[:10]}"
        headline = "✅ Scope & Revenue: all systems OK"
    else:
        subject = (
            f"[Scope & Revenue] ❌ ACTION NEEDED — {len(failed)} check"
            f"{'s' if len(failed) != 1 else ''} failing"
        )
        headline = f"❌ Scope & Revenue: {len(failed)} of {len(results)} checks failing"

    text_lines = [
        headline,
        f"Checked {checked_at}",
        "",
    ]
    for result in results:
        mark = "OK  " if result.ok else "FAIL"
        text_lines.append(f"[{mark}] {result.name} — {result.detail} ({result.duration_ms} ms)")
    if not ok:
        text_lines.extend(
            [
                "",
                "First things to check:",
                "- Vercel dashboard: latest deployment status and build logs",
                "- Render dashboard: scope-to-revenue-api service logs / free-tier status",
                "- Supabase dashboard: project status and database health",
                "- GitHub repo: visibility, homepage URL, README live link",
            ]
        )
    text_lines.extend(
        [
            "",
            f"Site: {web_url}",
            f"API health: {api_url}/api/health",
            f"Repo: https://github.com/{github_repo}",
        ]
    )
    text_body = "\n".join(text_lines) + "\n"

    accent = "#18794e" if ok else "#c4322b"
    rows = []
    for result in results:
        mark = "✅" if result.ok else "❌"
        color = "#18794e" if result.ok else "#c4322b"
        rows.append(
            "<tr>"
            f'<td style="padding:8px 10px;border-bottom:1px solid #e9e9ef;white-space:nowrap">{mark}</td>'
            f'<td style="padding:8px 10px;border-bottom:1px solid #e9e9ef;font-weight:600">{html.escape(result.name)}</td>'
            f'<td style="padding:8px 10px;border-bottom:1px solid #e9e9ef;color:{color}">{html.escape(result.detail)}</td>'
            "</tr>"
        )
    tip_html = ""
    if not ok:
        tip_html = (
            '<p style="margin:16px 0 4px;font-weight:600">First things to check:</p>'
            "<ul style=\"margin:0;padding-left:18px;color:#41434d\">"
            "<li>Vercel dashboard: latest deployment status and build logs</li>"
            "<li>Render dashboard: scope-to-revenue-api service logs / free-tier status</li>"
            "<li>Supabase dashboard: project status and database health</li>"
            "<li>GitHub repo: visibility, homepage URL, README live link</li>"
            "</ul>"
        )
    html_body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;max-width:680px;margin:0 auto;color:#16171d">'
        f'<h2 style="margin:0 0 4px;color:{accent}">{html.escape(headline)}</h2>'
        f'<p style="margin:0 0 16px;color:#71737f;font-size:13px">Checked {html.escape(checked_at)}</p>'
        '<table style="border-collapse:collapse;width:100%;font-size:13px">'
        + "".join(rows)
        + "</table>"
        + tip_html
        + '<p style="margin:16px 0 0;font-size:12px;color:#71737f">'
        + f'Site: <a href="{html.escape(web_url)}">{html.escape(web_url)}</a><br>'
        + f'API health: <a href="{html.escape(api_url)}/api/health">{html.escape(api_url)}/api/health</a><br>'
        + f'Repo: <a href="https://github.com/{html.escape(github_repo)}">github.com/{html.escape(github_repo)}</a>'
        + "</p></div>"
    )
    return subject, text_body, html_body


def resolve_email_config(
    env: Mapping[str, str] | None = None,
) -> tuple[str, dict[str, Any]]:
    source = os.environ if env is None else env

    def value(key: str) -> str:
        return (source.get(key) or "").strip()

    recipient = value("ALERT_TO_EMAIL") or DEFAULT_RECIPIENT
    resend_key = value("RESEND_API_KEY")
    if resend_key:
        return "resend", {
            "api_key": resend_key,
            "from": value("ALERT_FROM_EMAIL") or DEFAULT_RESEND_FROM,
            "to": recipient,
        }
    smtp_user = value("SMTP_USER")
    smtp_pass = value("SMTP_PASS")
    if smtp_user and smtp_pass:
        return "smtp", {
            "user": smtp_user,
            "password": smtp_pass,
            "host": value("SMTP_HOST") or DEFAULT_SMTP_HOST,
            "port": int(value("SMTP_PORT") or DEFAULT_SMTP_PORT),
            "from": value("ALERT_FROM_EMAIL") or smtp_user,
            "to": recipient,
        }
    return "none", {"to": recipient}


def send_via_resend(config: Mapping[str, Any], subject: str, text_body: str, html_body: str) -> None:
    payload = {
        "from": config["from"],
        "to": [config["to"]],
        "subject": subject,
        "text": text_body,
        "html": html_body,
    }
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config['api_key']}",
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:400]
        raise RuntimeError(f"Resend API error {exc.code}: {body}") from exc


def send_via_smtp(config: Mapping[str, Any], subject: str, text_body: str, html_body: str) -> None:
    message = EmailMessage()
    message["From"] = config["from"]
    message["To"] = config["to"]
    message["Subject"] = subject
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")
    context = ssl.create_default_context()
    host = str(config["host"])
    port = int(config["port"])
    if port == 465:
        with smtplib.SMTP_SSL(host, port, timeout=30, context=context) as server:
            server.login(str(config["user"]), str(config["password"]))
            server.send_message(message)
        return
    with smtplib.SMTP(host, port, timeout=30) as server:
        server.ehlo()
        server.starttls(context=context)
        server.ehlo()
        server.login(str(config["user"]), str(config["password"]))
        server.send_message(message)


def send_email(
    subject: str,
    text_body: str,
    html_body: str,
    *,
    env: Mapping[str, str] | None = None,
) -> str:
    kind, config = resolve_email_config(env)
    if kind == "resend":
        send_via_resend(config, subject, text_body, html_body)
    elif kind == "smtp":
        send_via_smtp(config, subject, text_body, html_body)
    else:
        raise RuntimeError(
            "Email delivery is not configured. Set RESEND_API_KEY, or SMTP_USER + SMTP_PASS."
        )
    return kind


def markdown_summary(headline: str, checked_at: str, results: list[CheckResult]) -> str:
    lines = [f"## {headline}", "", f"Checked {checked_at}", "", "| Status | Check | Detail |", "| --- | --- | --- |"]
    for result in results:
        mark = "PASS" if result.ok else "FAIL"
        detail = result.detail.replace("|", "\\|")
        lines.append(f"| {mark} | {result.name} | {detail} |")
    return "\n".join(lines) + "\n"


def _configure_console() -> None:
    """Avoid UnicodeEncodeError on Windows consoles that default to cp1252."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            with contextlib.suppress(ValueError, OSError):
                reconfigure(encoding="utf-8", errors="replace")


def _results_snapshot(results: list[CheckResult]) -> list[dict[str, Any]]:
    return [
        {
            "name": result.name,
            "ok": result.ok,
            "detail": result.detail,
            "duration_ms": result.duration_ms,
        }
        for result in results
    ]


def write_status_file(path: str, payload: Mapping[str, Any]) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _configure_console()
    parser = argparse.ArgumentParser(description="Check the Scope & Revenue live stack.")
    parser.add_argument("--dry-run", action="store_true", help="Run checks but do not send email")
    parser.add_argument("--json", action="store_true", help="Print raw results as JSON")
    parser.add_argument("--status-file", help="Write the check result as JSON to this path")
    parser.add_argument("--web-url", default=DEFAULT_WEB_URL)
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--github-repo", default=DEFAULT_GITHUB_REPO)
    args = parser.parse_args(argv)

    checker = ProjectChecker(args.web_url, args.api_url, args.github_repo)
    results = checker.run()
    checked_at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    ok = overall_ok(results)
    headline = (
        "Scope & Revenue: all systems OK"
        if ok
        else f"Scope & Revenue: {sum(not r.ok for r in results)} of {len(results)} checks failing"
    )
    payload = {
        "ok": ok,
        "checked_at": checked_at,
        "headline": headline,
        "checks": _results_snapshot(results),
    }

    if args.status_file:
        write_status_file(args.status_file, payload)

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(headline)
        for result in results:
            mark = "PASS" if result.ok else "FAIL"
            print(f"  [{mark}] {result.name} — {result.detail} ({result.duration_ms} ms)")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(markdown_summary(headline, checked_at, results))
            handle.write("\n")

    subject, text_body, html_body = build_report(
        results,
        checked_at=checked_at,
        web_url=args.web_url,
        api_url=args.api_url,
        github_repo=args.github_repo,
    )

    if args.dry_run:
        print("\n--- email preview (dry run) ---")
        print(f"Subject: {subject}")
        print(text_body)
        return 0 if ok else 1

    try:
        kind = send_email(subject, text_body, html_body)
    except Exception as exc:  # noqa: BLE001 - report delivery failure clearly
        print(f"Email delivery failed: {exc}", file=sys.stderr)
        return 1
    print(f"Report emailed via {kind} to {resolve_email_config()[1]['to']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
