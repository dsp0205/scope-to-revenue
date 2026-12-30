# Scope-to-Revenue

An interactive web app + background assistant that catches out-of-scope client email
requests, checks them against the signed contract and rate card, calculates the exact
quote in pure Python, waits for the owner's decision (**Quote**, **Absorb as Goodwill**,
or **Park for Next Month**), stages a reply draft (**never auto-sends**), and tracks
revenue protected at full list value.

**Stack:** Supabase Postgres (psycopg 3) · FastAPI + Pydantic AI 2 + DBOS + FastMCP
(Python 3.13) · Next.js 16 App Router (TypeScript) · AgentMail / Resend / console email
ingress adapters.

**Built by [Deep Pimpale](https://www.linkedin.com/in/deep-pimpale-15616a218/)** ·
[LinkedIn](https://www.linkedin.com/in/deep-pimpale-15616a218/) ·
[GitHub](https://github.com/dsp0205) ·
[Source repo](https://github.com/dsp0205/scope-to-revenue)

## Live demo

- **Try it (no login):** <https://scope-to-revenue.vercel.app/playground>
- Click **Rush deadline** → `$350.00` landing page + `$87.50` rush (25%) = `$437.50`, with the
  exact contract clauses, rate-card match, and staged decision trace.
- **Review Queue / Draft Preview / Revenue Tracker** are owner-only views behind `/login`.
- **API health:** <https://scope-to-revenue-api.onrender.com/api/health>
  (Render free tier can take ~30–60s to wake from idle; the playground shows a note and retries while it wakes).
- **Demo mode:** the public playground runs the deterministic `StubExtractor` (no LLM key,
  no API cost) — listed rate-card items are priced in Python and anything else is flagged
  `MANUAL_PRICING_REQUIRED` rather than guessed. Set `LLM_MODEL` + `OPENAI_API_KEY` on the
  backend to switch to Pydantic AI extraction under the daily spend cap.

## Live stack monitor

[`scripts/project_check.py`](scripts/project_check.py) checks the whole live stack with only
the Python standard library and emails a pass/fail report to `deeppimpale11@gmail.com`:

- Vercel pages (`/`, `/playground`, `/login`) and their key content/links
- Render API health + Supabase database ping (`/api/health` returns `status: ok`)
- Vercel → Render → Supabase proxy: scenarios, visitor demo entry, owner queue read, and the
  server-side owner key check (`/api/web/meta` reports `draft_only=true`)
- GitHub: repo public, homepage set to the live site, README links the live demo

[`.github/workflows/project-check.yml`](.github/workflows/project-check.yml) runs it on the
1st, 11th, 21st, and 31st at 06:00 UTC (`cron: "0 6 */10 * *"`, the closest GitHub cron to
every 10 days) and can also be run manually from the Actions tab. Each run commits
`.github/project-check-status.json`, a tiny heartbeat that keeps GitHub from disabling the
schedule after 60 days without repo activity. A passing run emails **"All systems OK"**; a
failing run emails **"ACTION NEEDED"** with every broken check and what to inspect.

**One-time email setup (needed before the first scheduled run):**

1. Create a free [Resend](https://resend.com) account with `deeppimpale11@gmail.com` and copy
   an API key. The default `onboarding@resend.dev` sender can deliver to that signup address
   without a custom domain.
2. Add it as a GitHub Actions secret (paste when prompted; never commit it):
   `gh secret set RESEND_API_KEY --repo dsp0205/scope-to-revenue`
3. Trigger a manual run: `gh workflow run project-check.yml --repo dsp0205/scope-to-revenue`
   (add `-f dry_run=true` to skip email). Alternatively use Gmail SMTP by adding `SMTP_USER`
   and `SMTP_PASS` (Gmail app password) secrets instead of `RESEND_API_KEY`.

Run locally without sending email: `python scripts/project_check.py --dry-run`.

## Status

- [x] **Development system** — cherry-picked ECC rules + 3 skills, `AGENTS.md`, `opencode.jsonc`
- [x] **Step 1** — repo skeleton, schema (`0001`–`0003`), Northstar Coffee demo seed, Docker-backed schema tests
- [x] **Step 2** — email ingress + strict RFC `Message-ID` dedupe (console / AgentMail / Resend adapters, Svix verification)
- [x] **Step 3** — contract scope checker + deterministic pricing + rush fee + manual-pricing flow + LLM spend guard
- [x] **Step 4** — Next.js dashboard: Live Playground, Review Queue, Request/Draft Preview, Revenue Tracker, owner login
- [x] **Step 5** — DBOS 48-hour follow-up timer (with fallback poller) + FastMCP server with 4 tools
- [x] **Step 6** — 19 adversarial/guardrail test groups, CI workflow, deployment guide
- [x] **Live deployment** — Supabase Postgres + Render backend + Vercel Next.js demo
  (`https://scope-to-revenue.vercel.app/playground`)

## Hard guardrails (enforced in code + tests)

1. **No AI math.** The LLM only extracts descriptions, quantities, optional SKU guesses and
   clause refs into a strict Pydantic schema. Every price, subtotal, rush fee and total is
   computed in pure Python (`pricing.py`) from the rate card and contract policy.
2. **Draft-only email.** There is no send endpoint and no provider send method. Decisions
   only store `draft_subject` / `draft_body` in Postgres; `draft_provider_id` stays `null`.
3. **Strict idempotency.** `inbound_emails.rfc_message_id` is `UNIQUE`. The insert with
   `ON CONFLICT DO NOTHING` runs before the automated-email filter, before contract
   lookup, and before any extraction/AI call.
4. **Full list-price logging.** Quote, Absorb as Goodwill, and Park all append the full
   list value to the append-only `revenue_log`. `revenue_summary` reads each request's
   latest value-bearing event ordered by `revenue_log.entry_no`.
5. **No hallucinated rates.** Any item without an active rate-card match (and without a
   verified in-scope clause) is flagged `MANUAL_PRICING_REQUIRED`. The owner must enter
   integer cents before a decision can be staged. A listed SKU is always priced even if
   the extractor claims `in_scope=True`; manual-priced lines are excluded from the rush
   fee (the owner can include any premium in the manual price).

## Quick start (local, Docker only — no cloud accounts needed)

```powershell
# 1. Environment
Copy-Item .env.example .env
Copy-Item apps\web\.env.example apps\web\.env.local   # optional; defaults work locally

# 2. Persistent dev Postgres on 127.0.0.1:55432 (migrations + seed + dbos_system db)
& .\scripts\db-up.ps1                 # add -Reset to rebuild from scratch

# 3. Backend API on http://127.0.0.1:8000 (deterministic stub extractor, console provider)
cd backend
uv sync
uv run scope-to-revenue serve --port 8000

# 4. Web dashboard on http://localhost:3000 (new terminal)
cd apps\web
npm ci
npm run dev
```

Open <http://localhost:3000> → **Playground** to run the four sample emails or a custom
email, and **Owner demo** to open the shared owner workspace with one click (no key needed).
The dev owner key `dev-owner-key` on the same page only unlocks the Reset demo control.

Backend CLI (run from `backend/`):

```powershell
uv run scope-to-revenue scenarios
uv run scope-to-revenue run-scenario rush_deadline
uv run scope-to-revenue list --status pending_decision
uv run scope-to-revenue dispatch-reminders
uv run scope-to-revenue revenue
uv run scope-to-revenue reset-demo
uv run scope-to-revenue mcp        # stdio FastMCP server (4 tools)
```

## Tests and verification

```powershell
# Database schema: ephemeral Docker Postgres, all migrations, seed twice, SQL assertions
& .\scripts\db-test.ps1

# Backend: Docker Postgres integration tests + pure unit + adversarial guardrail suite
cd backend
uv run pytest
uv run ruff check .

# Web: unit tests, typecheck, production build
cd ..\apps\web
npm test
npm run typecheck
npm run build
```

The backend test suite starts its own ephemeral Docker Postgres (`postgres:17-alpine`,
host port `55433`), applies all migrations, seeds before each test, and covers: pure
pricing/rush math, all 4 golden scenarios, webhook signature verification, provider
payload normalization, Pydantic AI extraction with a test model + spend guard, API
end-to-end flows, MCP tool calls, DBOS workflow scheduling, filters, drafts, sanitization,
and 19 groups of adversarial/guardrail cases (`backend/tests/test_adversarial.py`), plus the
live-stack monitor checks (`backend/tests/test_project_check.py`).

## Repository layout

```
AGENTS.md                     # Agent workflow + hard business guardrails
opencode.jsonc                # Loads vendored ECC rules via `instructions`
.github/workflows/ci.yml      # Backend (schema + ruff + pytest) and web (typecheck + test + build)
.github/workflows/project-check.yml  # Every-10-days live stack check + email report
docs/DEPLOY.md                # Supabase + backend + Vercel + email provider deploy guide
.agents/                      # Vendored ECC rules/skills (no plugins/hooks)
apps/web/                     # Next.js 16 dashboard (BFF routes, owner cookie auth, 4 views)
backend/
  pyproject.toml              # Python 3.13, FastAPI, Pydantic AI, DBOS, FastMCP, psycopg
  fixtures/scenarios.json     # 4 golden emails + expected pricing
  src/scope_to_revenue/
    app.py                    # FastAPI app, owner auth, error envelope, reminder poller
    pipeline.py               # dedupe -> filter -> extract -> pure-Python audit
    repository.py             # all Postgres writes/reads (transactions, ledger, reminders)
    pricing.py                # business-hours rush math + audit + reprice (pure)
    drafts.py                 # deterministic Quote / Goodwill / Park / follow-up drafts
    extraction.py             # Pydantic AI extractor + deterministic stub + prompt
    spend.py                  # LLM daily spend guard (Postgres micro-USD ledger)
    filters.py                # automated-email pre-filter + HTML-to-text fallback
    providers.py              # console / AgentMail / Resend adapters + Svix verification
    webhooks.py               # Svix HMAC signature computation/verification (stdlib)
    workflows.py              # DBOS durable 48h follow-up + Noop fallback scheduler
    mcp_server.py             # FastMCP stdio tools
    cli.py                    # `scope-to-revenue` CLI
    schemas.py, sanitize.py, errors.py, ratelimit.py, config.py
  tests/                      # pytest suite (unit + integration + adversarial)
supabase/
  migrations/                 # 0001_init, 0002_manual_priced, 0003_llm_spend
  seed.sql                    # Northstar Coffee demo contract, clauses, rate card
  tests/0001_schema_test.sql  # SQL invariants / RLS checks
scripts/
  db-up.ps1                   # persistent dev Postgres (55432) + migrations + seed
  db-test.ps1                 # ephemeral schema verification (55432/55439)
  project_check.py            # live Vercel/Render/Supabase/GitHub monitor + email report
```

## API surface

Public:
- `GET /api/health`
- `GET /api/scenarios`
- `POST /api/playground/run` — scenario id or custom email; forced to the demo client; rate-limited per IP; forwards `Retry-After`
- `POST /api/webhooks/email/{console|agentmail|resend}` — signature-verified ingress; console disabled in production

Owner (`Authorization: Bearer <OWNER_ACCESS_KEY>`):
- `GET /api/meta` · `GET /api/requests` · `GET /api/requests/{id}` · `POST /api/requests/{id}/decision`
- `POST /api/requests/{id}/client-response` · `POST /api/requests/{id}/reminder`
- `POST /api/reminders/dispatch` · `GET /api/revenue` · `POST /api/admin/reset-demo`

The Next.js app never exposes the owner key to the browser: `/api/auth/demo` issues a
signed HttpOnly `str_owner_session` cookie with the `demo` visitor role for the shared demo
workspace (disable with `PUBLIC_DEMO_ACCESS=false`), while `/api/auth/login` verifies the
owner key against the backend and issues the `owner` role cookie that also allows
Reset demo. `/api/web/*` proxy routes attach the owner Bearer header server-side.

## Key decisions

- **Auth / exposure:** owner dashboard behind a signed HttpOnly cookie (`SESSION_SECRET`);
  public demo entry issues a `demo`-role visitor session for the shared demo workspace
  (`PUBLIC_DEMO_ACCESS=false` disables it); the key-verified `owner` role alone can reset
  the demo; public playground forced to the demo client (`clients.is_demo = true`) server-side and
  rate-limited; RLS enabled with zero policies on all 9 tables. The browser never touches
  Postgres; server code uses `DATABASE_URL` (service-role equivalent).
- **Rush rule:** 25% (`2500 bps`) when the requested deadline is under 48 **business** hours,
  configured per contract (timezone, business hours start/end). `business_seconds_between`
  computes Mon–Fri business time; holidays are not yet subtracted.
- **Manual pricing:** unlisted items start `manual_pricing_required`; the owner supplies
  integer cents via the decision form; items become `manual_priced` with
  `line_total_cents = quantity * unit_price_cents`; excluded from rush fee.
- **LLM spend guard:** when `LLM_MODEL` is set, today's UTC spend is summed from
  `llm_spend_log` (integer micro-USD); the remaining budget is passed to Pydantic AI's
  `UsageLimits(cost_limit=...)`; fail closed when the cap is reached. Without `LLM_MODEL`,
  the deterministic `StubExtractor` runs (no API key, no cost).
- **Email providers:** AgentMail (`message.received`, Svix-signed; `body_url` fetched with
  the API key when needed) and Resend (`email.received`, Svix-signed metadata; body fetched
  from `GET /emails/receiving/{email_id}` with `RESEND_API_KEY`). Signatures use pure
  stdlib HMAC with a 5-minute tolerance.
- **Follow-ups:** after Quote/Absorb/Park with a quote value, a 48-hour follow-up is
  scheduled. With `DBOS_ENABLED=true`, DBOS persists the timer in the system database;
  otherwise a lightweight poller and `POST /api/reminders/dispatch` process due reminders.
  Reminder staging is idempotent and never sends.
- **Deploy:** see [docs/DEPLOY.md](docs/DEPLOY.md). Production runs on Supabase Postgres
  (session pooler) + Render (FastAPI) + Vercel (Next.js). The current public deployment uses
  the console email provider and deterministic extractor; AgentMail/Resend and `LLM_MODEL`
  are optional follow-on env vars on Render.
