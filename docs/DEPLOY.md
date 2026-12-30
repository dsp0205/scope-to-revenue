# Deployment guide (free-tier friendly)

This project has been fully verified locally against Docker Postgres and the deterministic
stub extractor. Going live requires accounts/credentials for the services below. Nothing
in the app sends email — drafts are only stored in Postgres for you to copy/send.

## 1. Database — Supabase (free tier)

1. Create a free project at <https://supabase.com>.
2. In **SQL Editor -> New query**, run in order:
   - `supabase/migrations/0001_init.sql`
   - `supabase/migrations/0002_manual_priced.sql`
   - `supabase/migrations/0003_llm_spend.sql`
   - `supabase/seed.sql` (demo client/contract/rate card; safe to re-run)
   You can also run the files with `psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f <file>`.
3. Copy the **direct connection** (or session pooler) URI into `DATABASE_URL` on the
   backend host. Use `sslmode=require`. Avoid the transaction-mode pooler for the backend
   if you enable DBOS (durable timers need session semantics); session pooler/direct works.
4. Verify RLS is deny-by-default and all checks pass locally with `& .\scripts\db-test.ps1`.
5. Seed data is demo data. For a real client, insert rows in `clients`, `contracts`,
   `contract_clauses`, and `rate_card_items` (all money in integer cents).

## 2. Backend — FastAPI on a free web service

Good free-tier options: Render Web Service, Railway trial, Fly.io. Use the `backend/`
directory as the service root.

- **Build:** `pip install uv && uv sync --frozen --no-dev` (Python 3.13 via `.python-version`)
- **Start:** `uv run scope-to-revenue serve --host 0.0.0.0 --port $PORT`
  (or `uv run uvicorn scope_to_revenue.app:create_app --factory --host 0.0.0.0 --port $PORT`)

### Render Blueprint (repo-root `render.yaml`)

1. Push this repo to GitHub.
2. In Render: **New -> Blueprint**, select the repo, and apply `render.yaml`.
3. Enter the two prompted secrets when prompted:
   - `DATABASE_URL` — your Supabase session pooler URI (with `?sslmode=require`)
   - `OWNER_ACCESS_KEY` — the same random key in your local `.env`
4. Wait for `/api/health` to return `"status": "ok"`. Copy the service URL
   (`https://scope-to-revenue-api.onrender.com`) — that is your `BACKEND_URL`.
5. Optionally later in the Render dashboard: set `EMAIL_PROVIDER` to `agentmail` or `resend`
   plus the provider secrets, add `CORS_ORIGINS`, or set `DBOS_ENABLED=true` +
   `DBOS_SYSTEM_DATABASE_URL` (same Supabase session pooler URI) for durable timers.

Render's free plan sleeps after idle; incoming webhooks wake the service and the
in-process fallback poller dispatches due follow-ups on the next request/startup.

Required environment variables (see `.env.example` for the complete list):

| Variable | Value / notes |
| --- | --- |
| `APP_ENV` | `prod` (disables console webhook, refuses default owner key) |
| `DATABASE_URL` | Supabase Postgres URI |
| `OWNER_ACCESS_KEY` | Long random secret (e.g. `openssl rand -hex 32`); browser never receives it |
| `SESSION_SECRET` | Long random secret shared with the web host (used by Next.js) |
| `BACKEND_URL` | Public URL of this backend (used by the web app) |
| `CORS_ORIGINS` | Your web origin, e.g. `https://your-app.vercel.app` |
| `EMAIL_PROVIDER` | `agentmail` or `resend` (not `console` in prod) |
| `AGENTMAIL_API_KEY`, `AGENTMAIL_INBOX_ID`, `AGENTMAIL_WEBHOOK_SECRET` | Required for AgentMail |
| `RESEND_API_KEY`, `RESEND_WEBHOOK_SECRET` | Required for Resend |
| `DBOS_ENABLED` | `true` to use durable DBOS timers (optional; fallback poller works without it) |
| `DBOS_SYSTEM_DATABASE_URL`, `DBOS_SYSTEM_SCHEMA` | DBOS state DB/schema; defaults to `DATABASE_URL` / `dbos_system` |
| `LLM_MODEL` | Empty = deterministic stub extractor (free, no API key). Set e.g. `openai:gpt-4.1-mini` to use an LLM |
| `OPENAI_API_KEY` | Required only when `LLM_MODEL` is set |
| `LLM_DAILY_SPEND_CAP_USD` | Daily UTC cap, default `1.00`; fail-closed via `llm_spend_log` |
| `REMINDER_DELAY_SECONDS`, `REMINDER_POLL_SECONDS` | Default 48h / 15s |
| `PLAYGROUND_RATE_LIMIT`, `PLAYGROUND_RATE_WINDOW_SECONDS` | Public playground per-IP limit (default 20 / 60s) |

Notes:
- Free web services may sleep when idle. Incoming webhooks wake the service. DBOS timers
  persist in Postgres and resume after sleep; alternatively call
  `POST /api/reminders/dispatch` (owner auth) from a cron job or run
  `uv run scope-to-revenue dispatch-reminders`.
- `/api/health` is public for uptime checks.
- The console webhook returns 404 in production by design.

## 3. Email ingress

### AgentMail
1. Create an inbox and API key.
2. Set `EMAIL_PROVIDER=agentmail`, `AGENTMAIL_API_KEY`, `AGENTMAIL_INBOX_ID`,
   `AGENTMAIL_WEBHOOK_SECRET` (the `whsec_...` signing secret).
3. Point the `message.received` webhook at
   `https://<backend-host>/api/webhooks/email/agentmail`.
4. Webhooks are Svix-signed; wrong/stale signatures return 401, missing secret 503.

### Resend
1. Verify a domain and create an API key with receiving access.
2. Set `EMAIL_PROVIDER=resend`, `RESEND_API_KEY`, `RESEND_WEBHOOK_SECRET`.
3. Add an `email.received` webhook to
   `https://<backend-host>/api/webhooks/email/resend`.
4. Resend's webhook is metadata-only; the backend fetches the body from
   `GET https://api.resend.com/emails/receiving/{email_id}` with the API key.

Both providers: duplicate `Message-ID`s are rejected before the filter or any AI call.

## 4. Web dashboard — Vercel (free Hobby) or any Node host

Deploy `apps/web` (Next.js 16, Node 22+).

- **Build:** `npm ci && npm run build`
- **Start:** `npm run start` (Vercel handles this automatically; set root directory `apps/web`)

Environment variables (server-side only — never prefix with `NEXT_PUBLIC_`):

| Variable | Value |
| --- | --- |
| `BACKEND_URL` | Public HTTPS URL of the backend |
| `OWNER_ACCESS_KEY` | Same long random key as the backend |
| `SESSION_SECRET` | Same random secret used to sign the HttpOnly session cookie |
| `PUBLIC_DEMO_ACCESS` | Optional; defaults to enabled. Set `false` to require the owner key |

Visitors open `https://<web-host>/login` and click **Open the owner demo — no key needed**.
`POST /api/auth/demo` sets an HMAC-signed `str_owner_session` cookie (HttpOnly, SameSite=Lax,
Secure in production, 7-day TTL) with the `demo` role. That role can explore the queue,
decisions, drafts, and revenue but cannot call Reset demo. `PUBLIC_DEMO_ACCESS=false` turns
the visitor entry off.

The owner key path stays available under **Have the owner access key?** on the same page:
the key is verified against the backend and exchanged for the `owner` role cookie, which
requires the backend owner key and unlocks Reset demo. Owner BFF routes verify the cookie
and attach the Bearer key server-side. Public playground routes never attach the owner key.

## 5. Post-deploy checklist

1. `GET https://<backend-host>/api/health` returns ok.
2. `GET https://<web-host>/api/web/scenarios` returns the 4 demo scenarios.
3. Sign in on `/login` and run `standard_add_on` in `/playground`; expect `$350.00`, no rush.
4. Send a test email to the AgentMail/Resend inbox: the request appears in `/queue`; the
   same `Message-ID` delivered twice is ignored as a duplicate.
5. Choose **Quote** on a request: `/requests/<id>` shows the draft preview; `draft_provider_id`
   stays `null`; `/revenue` protects the full list value.
6. For Goodwill and Park, confirm `revenue_log` still records the full list value.
7. Send a request containing an unlisted item: it is `MANUAL_PRICING_REQUIRED` until you
   enter integer cents in the decision form.
8. If `LLM_MODEL` is enabled, check `llm_spend_log` accumulates micro-USD cost and that
   extraction stops once `LLM_DAILY_SPEND_CAP_USD` is reached.
9. Trigger **Project health check** from the GitHub Actions tab (or `gh workflow run
   project-check.yml`) and confirm the report arrives at `deeppimpale11@gmail.com`.

## 6. Project health monitor

[`.github/workflows/project-check.yml`](../.github/workflows/project-check.yml) runs
`scripts/project_check.py` on the 1st, 11th, 21st, and 31st at 06:00 UTC and emails
`deeppimpale11@gmail.com` via Resend (repository secret `RESEND_API_KEY`) or Gmail SMTP
(secrets `SMTP_USER` + `SMTP_PASS`). Optional repository variables: `ALERT_FROM_EMAIL`,
`SMTP_HOST`, `SMTP_PORT`; optional `ALERT_TO_EMAIL` overrides the recipient. Each run also
commits `.github/project-check-status.json` to record the latest result and keep scheduled
workflows from being disabled after 60 days without repository activity. Run it manually
from the Actions tab (set `dry_run` to skip email) or locally:
`python scripts/project_check.py --dry-run`.

## 7. Rollback / reset

- Demo data only: `POST /api/admin/reset-demo` (owner auth) or `uv run scope-to-revenue reset-demo`.
- Never delete rows referenced by `revenue_log` (append-only ledger, `ON DELETE RESTRICT`).
- Rotate `OWNER_ACCESS_KEY`/`SESSION_SECRET` if exposed; old session cookies become invalid
  when `SESSION_SECRET` changes.
