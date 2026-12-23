# Scope & Revenue web app (Next.js)

Next.js 16 (App Router, TypeScript, React 19) dashboard for Scope-to-Revenue. The browser
only talks to Next.js route handlers; those handlers proxy to the Python backend, attaching
the owner Bearer key server-side only for owner routes. The browser never sees
`OWNER_ACCESS_KEY` or the database connection.

## Views

| Route | Access | Purpose |
| --- | --- | --- |
| `/login` | public | Enter the owner access key; verified against backend `/api/meta`, sets signed HttpOnly `str_owner_session` cookie. |
| `/playground` | public | Run the 4 golden scenarios or a custom email (forced demo client) and inspect pricing trace, clauses, rush fee, sender mismatch, manual items. |
| `/queue` | owner | Review Queue tabs (pending decision, draft staged, awaiting client, closed), dispatch due follow-ups, reset demo data. |
| `/requests/[id]` | owner | Audit view, decision form (Quote / Absorb as Goodwill / Park for Later), manual-price inputs (integer-cent parser), Draft Preview (draft-only banner, copy, follow-up staging, simulated client approved/declined). |
| `/revenue` | owner | Stat cards + append-only revenue ledger table. |

## Environment

Copy `.env.example` to `.env.local` (gitignored) or set these on the host:

| Variable | Notes |
| --- | --- |
| `BACKEND_URL` | Backend base URL (default `http://127.0.0.1:8000`) |
| `OWNER_ACCESS_KEY` | Must match the backend; never use `NEXT_PUBLIC_` |
| `SESSION_SECRET` | Long random HMAC secret for the session cookie (dev fallback exists; set in production) |

## Run locally

Start the backend first (see root `README.md`), then:

```powershell
cd apps\web
npm ci
npm run dev        # http://localhost:3000
```

Sign in with the dev key `dev-owner-key` when the backend uses its default dev key.

## Verify

```powershell
npm test           # vitest unit tests (format, auth token, backend proxy)
npm run typecheck  # tsc --noEmit
npm run build      # production build
```

## BFF routes

- Public: `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/web/scenarios`,
  `POST /api/web/playground/run` (forwards `X-Forwarded-For` so backend rate limiting sees
  the client IP).
- Owner (cookie-gated): `GET /api/web/meta`, `/api/web/requests`, `/api/web/requests/[id]`,
  `POST .../decision`, `POST .../client-response`, `POST .../reminder`,
  `POST /api/web/reminders/dispatch`, `GET /api/web/revenue`, `POST /api/web/admin/reset-demo`.

Id routes validate UUIDs before proxying. Backend error envelopes and `Retry-After` headers
are forwarded unchanged. Draft-only: there is no send endpoint or send button in the UI.
