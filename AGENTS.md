# Scope-to-Revenue — Agent Instructions

Greenfield project. An interactive web app + background assistant that catches out-of-scope client email requests, checks them against the signed contract and rate card, calculates the exact quote, waits for the owner's decision (Quote / Absorb as Goodwill / Park for Later), stages a reply draft, and tracks revenue.

Stack: Supabase Postgres (psycopg 3) + Next.js 16 (TypeScript) frontend + Python 3.13 backend (FastAPI, Pydantic AI 2, DBOS, FastMCP) + AgentMail/Resend/console email ingress. Status: Steps 1–6 complete and verified locally (Docker Postgres, deterministic stub extractor, Next.js build/unit/E2E smoke). Remaining external work: live Supabase/AgentMail/Resend/LLM credentials and cloud deploy (see `docs/DEPLOY.md`).

## Workflow (ECC Loop)

For every feature or step, follow: **Plan -> Write Failing Tests (TDD) -> Implement -> Review -> Verify**.

- Never write production code before outlining the plan and confirming test cases.
- After every edit, run the actual tests before claiming completion:
  - Database / schema changes: `& .\scripts\db-test.ps1` (PowerShell; ephemeral Docker Postgres; applies every migration, runs the seed twice, runs the SQL schema tests).
  - Python backend (from `backend/`): `uv run pytest` and `uv run ruff check .` (pytest starts its own ephemeral Docker Postgres on port 55433).
  - Web (from `apps/web/`): `npm test`, `npm run typecheck`, `npm run build`.
  - If a runner or Docker is unavailable, say so explicitly instead of claiming tests passed.
- Use the project skills when relevant:
  - `tdd-workflow` — writing a new feature, fixing a bug, refactoring, or writing failing tests first.
  - `security-review` — auth, user input, secrets, API endpoints, webhooks, RLS/permissions, payments.
  - `verification-loop` — verifying completed work before calling a task done or opening a PR.
- Coding rules are auto-loaded from `.agents/rules/ecc/` (common, python, typescript). Follow them.

## Upstream Note (Cherry-Picked ECC)

Only selected ECC rules and three skills are vendored under `.agents/` (see `.agents/ecc/UPSTREAM.md`). ECC's plugins, hooks, agents, commands, and scripts are deliberately **not** installed. Ignore any references inside the vendored files to `~/.claude`, `.claude/...`, `ecc:*` subagents, `/ecc:*` commands, or `$ECC_ROOT/scripts/...`; use OpenCode's built-in tools, the skills above, and the project's own scripts instead.

## Hard Business Guardrails (Never Violate)

1. **No AI math:** The LLM only extracts requested items, contract clauses, and deadlines into a strict Pydantic schema. Pure Python code computes all SKU prices, totals, and rush fees.
2. **Draft-only email safety:** Never implement or call an auto-send email endpoint. Outgoing client replies are only ever saved as drafts.
3. **Strict idempotency:** Every incoming email is deduplicated by its RFC `Message-ID` in Supabase before any AI call runs.
4. **Full list-price logging:** Even when the owner chooses "Absorb as Goodwill" or "Park for Next Month," log the full list-price value in `revenue_log`.
5. **No hallucinated rates:** Any requested item not found in `rate_card` is flagged as `MANUAL_PRICING_REQUIRED` for human pricing — never invent a number.

## Project Conventions

- All money is stored and calculated as integer cents (`*_cents`); never use floats for money.
- The LLM never decides a price, applies a fee, or computes a total.
- `scope_requests` / decisions are state transitions; `revenue_log` is an append-only ledger.
- Secrets stay in environment variables (`.env` is gitignored); never commit keys or hardcode them.
- Never expose the Supabase service-role key to the browser. RLS is deny-by-default; browser access goes through server routes.
- Rush fee default: 25% (2500 bps) when the requested deadline is under 48 business hours; keep the rule in one pure, unit-tested function driven by contract settings.

## Repository Layout

```
AGENTS.md                 # This file
opencode.jsonc            # Loads the curated rule files via `instructions`
.github/workflows/ci.yml  # Backend (schema + ruff + pytest) and web (typecheck + test + build)
docs/DEPLOY.md            # Supabase + backend + web + email provider deployment guide
.agents/
  rules/ecc/              # Vendored ECC rules (common, python, typescript)
  skills/                 # Vendored ECC skills (tdd-workflow, security-review, verification-loop)
  ecc/                    # Upstream metadata + MIT license
apps/web/                 # Next.js 16 app (playground, owner queue, request/draft, revenue)
backend/
  fixtures/scenarios.json # 4 golden emails + expected pricing
  src/scope_to_revenue/   # FastAPI app, pipeline, pricing, drafts, extraction, providers, DBOS, MCP, CLI
  tests/                  # pytest suite incl. test_adversarial.py (19 guardrail groups)
supabase/
  migrations/             # 0001_init.sql, 0002_manual_priced.sql, 0003_llm_spend.sql
  seed.sql                # Northstar Coffee demo data
  tests/0001_schema_test.sql
scripts/db-up.ps1         # persistent dev Postgres (55432) + migrations + seed
scripts/db-test.ps1       # ephemeral Docker-backed schema check
```

## Data Layer Decisions

- RLS is deny-by-default on all 9 tables (zero policies). Server code connects directly to Postgres as the backend role; the browser never touches the database, and owner routes are gated by a signed HttpOnly session cookie with the owner key held server-side. The public playground is restricted to the demo client (`clients.is_demo = true`) and rate-limited.
- Idempotency key is `inbound_emails.rfc_message_id` (`UNIQUE`); use `ON CONFLICT DO NOTHING` before any AI call.
- `scope_request_items` is a consistency-checked snapshot: `included` (contract-covered, no price), `priced` (listed SKU, `line_total_cents = quantity * unit_price_cents`), `manual_priced` (human-entered integer cents), or `manual_pricing_required` (unlisted SKU, no price). Listed SKUs are always priced from the rate card even if extraction claims `in_scope`; manual-priced lines are excluded from the rush fee.
- `revenue_summary` view reads each request's latest value-bearing `revenue_log` event ordered by `entry_no` (identity column), never by `created_at` (events in one transaction share a timestamp).
- `llm_spend_log` tracks integer token counts and micro-USD cost; the extractor fails closed when today's UTC spend reaches `LLM_DAILY_SPEND_CAP_USD`. Leave `LLM_MODEL` empty for the free deterministic stub extractor.
- Text entering Postgres is sanitized (`sanitize.py`) to strip NUL/control characters; manual prices reject booleans, negatives, non-integers, and values above the cap.
