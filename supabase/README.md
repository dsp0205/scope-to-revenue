# Database (Supabase Postgres)

## Apply to a hosted Supabase project

1. Create a free project at <https://supabase.com>.
2. Open **SQL Editor -> New query** and run the migrations in order:
   1. `migrations/0001_init.sql` — 8 domain tables + `revenue_summary` view + RLS deny-by-default
   2. `migrations/0002_manual_priced.sql` — `manual_priced` state, `rush_applied`, `draft_subject`
   3. `migrations/0003_llm_spend.sql` — append-only `llm_spend_log` (integer micro-USD)
3. Run `seed.sql`. The seed is safe to re-run: it upserts the demo client, contract,
   clauses, and rate card. Restart the backend after re-seeding.
4. Copy the project URL, anon key, and service-role key into `.env` if you use Supabase
   client libraries; the backend only needs the Postgres connection string in
   `DATABASE_URL`. The service-role key is server-side only.

`seed.sql` is demo/dev data and is not meant for production. For real clients, insert
rows into `clients`, `contracts`, `contract_clauses`, and `rate_card_items` with money in
integer cents.

## Verify locally (no Supabase account needed)

Requires Docker. From the repo root:

```powershell
& .\scripts\db-test.ps1     # ephemeral container, all migrations, seed twice, SQL tests
& .\scripts\db-up.ps1       # persistent dev Postgres on 127.0.0.1:55432 (+ dbos_system db)
```

`db-test.ps1` starts an ephemeral `postgres:17-alpine` container, applies every migration
from `migrations/*.sql` in order, runs the seed **twice** (proving idempotency), runs
`tests/0001_schema_test.sql`, and removes the container.

## Schema map

| Table | Purpose |
| --- | --- |
| `clients` | Clients; `is_demo` marks the single public-playground client. |
| `contracts` | Signed agreements + per-contract rush policy (timezone, business hours, threshold, fee in bps). |
| `contract_clauses` | Exact clause text cited by audits (`in_scope`, `out_of_scope`, `not_included`, `process`). |
| `rate_card_items` | Global add-on price list (`sku` unique, integer cents). Anything missing is `manual_pricing_required`. |
| `inbound_emails` | Raw ingress log; `rfc_message_id` is `UNIQUE` (dedupe with `ON CONFLICT DO NOTHING` before any AI call). |
| `scope_requests` | One audited request per accepted email: deadline, sender-mismatch flag, extraction JSON, money totals, `rush_applied`, decision, draft subject/body + reminder fields. |
| `scope_request_items` | Itemized snapshot: `included` (contract-covered, no price), `priced` (rate card), `manual_pricing_required` (unlisted, no price), or `manual_priced` (human-entered unit price). |
| `revenue_log` | Append-only ledger with `entry_no` identity ordering. Full list value is logged for Quote, Goodwill, and Park. |
| `revenue_summary` (view) | Tracker totals from each request's latest value-bearing ledger event ordered by `entry_no`. |
| `llm_spend_log` | Append-only LLM usage ledger (integer tokens and micro-USD cost) used by the daily spend guard. |

## Invariants enforced by the database

- **Money:** all amounts are integer cents; `total_cents = subtotal_cents + rush_fee_cents`.
- **Priced lines:** `line_total_cents = quantity * unit_price_cents` and a listed SKU is required.
- **Manual-priced lines:** `line_total_cents = quantity * unit_price_cents`; no rate-card SKU required (human-entered integer cents, capped in app validation; line totals capped at $10,000,000).
- **Manual-required lines:** `manual_pricing_required` items carry no price until a human sets it.
- **Included lines:** contract-covered items carry no SKU or price.
- **Sender mismatch:** cannot be `true` without a non-blank explanation.
- **Decisions:** `decision` and `decided_at` must be set together.
- **Ledger ordering:** `revenue_log.entry_no` (identity, unique) defines write order, so
  "latest event per request" is deterministic even when events share a transaction timestamp.
- **Ledger safety:** requests/clients referenced by ledger rows cannot be deleted (`ON DELETE RESTRICT`).
- **RLS:** enabled on all nine tables with zero policies (deny-by-default). Server code
  connects directly to Postgres as the backend role; browser code never queries tables.
  `revenue_summary` uses `security_invoker = true` so it cannot bypass RLS.

## Demo seed

- **Client:** Northstar Coffee (`northstar-coffee`, `is_demo = true`), contact
  Maya Lindqvist `<maya@northstarcoffee.example>`.
- **Contract:** Monthly Brand & Web Retainer, signed 2026-01-15; business hours
  Mon-Fri 09:00-17:00 `America/New_York`; rush = 2500 bps (25%) under 48 business hours.
- **Clauses:** 1.1 Services Included, 2.1 Out-of-Scope Work, 2.2 Add-On Rate Card and Rush Fee,
  2.3 Explicitly Not Included, 5.1 Authorized Contact.
- **Rate card:** `LANDING-PAGE` $350.00/page, `MAILCHIMP-SETUP` $450.00/setup, both rush-eligible.
- **Golden email fixtures:** `../backend/fixtures/scenarios.json` (Standard Add-On,
  Rush Deadline, Mismatched Sender, Unlisted Request) with expected pricing.
