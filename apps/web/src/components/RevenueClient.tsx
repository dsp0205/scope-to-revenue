"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/Badge";
import { apiFetch } from "@/lib/client";
import {
  eventLabel,
  eventTone,
  formatCents,
  formatDateTime,
} from "@/lib/format";
import type { RevenueTracker } from "@/lib/types";

function Metadata({ metadata }: { metadata: Record<string, unknown> }) {
  const entries = Object.entries(metadata).filter(
    ([key, value]) =>
      value !== null &&
      value !== undefined &&
      key !== "draft_only" &&
      key !== "force" &&
      !(typeof value === "object" && Object.keys(value as object).length === 0),
  );
  if (entries.length === 0) {
    return <span className="muted">—</span>;
  }
  return (
    <>
      {entries.map(([key, value]) => {
        if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
          return (
            <span className="meta-chip" key={key}>
              {key}: {String(value)}
            </span>
          );
        }
        if (key === "manual_prices" && value && typeof value === "object") {
          return Object.entries(value as Record<string, unknown>).map(([itemId, cents]) =>
            typeof cents === "number" ? (
              <span className="meta-chip" key={`${key}-${itemId}`}>
                manual price {itemId.slice(0, 8)}: {formatCents(cents)}
              </span>
            ) : null,
          );
        }
        return (
          <span className="meta-chip" key={key}>
            {key}: {JSON.stringify(value)}
          </span>
        );
      })}
    </>
  );
}

export function RevenueClient() {
  const [tracker, setTracker] = useState<RevenueTracker | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    const response = await apiFetch<RevenueTracker>("/api/web/revenue?limit=200");
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok || !response.data) {
      setError(response.error ?? "Could not load revenue.");
      setLoading(false);
      return;
    }
    setTracker(response.data);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const summary = tracker?.summary;

  return (
    <div>
      <div className="page-head">
        <div className="page-head-copy">
          <span className="eyebrow">Owner desk · revenue tracker</span>
          <h1 className="page-title">Revenue protected, with every decision on the record.</h1>
          <p className="lede">
            Quotes, approvals, goodwill, and parked work all keep their full list value in the
            append-only ledger. Nothing is silently absorbed or forgotten.
          </p>
        </div>
        <div className="head-actions">
          <button type="button" className="btn btn-secondary" onClick={() => void load()} disabled={loading}>
            Refresh
          </button>
          <Link href="/queue" className="btn btn-primary">
            Go to Review Queue
          </Link>
        </div>
      </div>

      {error ? (
        <div className="alert alert-red" role="alert" style={{ marginBottom: 16 }}>
          {error}
        </div>
      ) : null}

      {loading && !tracker ? (
        <div className="empty">Loading revenue…</div>
      ) : tracker && summary ? (
        <div className="stack" style={{ gap: 22 }}>
          <div className="stat-grid">
            <div className="stat hero">
              <div className="stat-label">Revenue protected</div>
              <div className="stat-value">{formatCents(summary.revenue_protected_cents)}</div>
              <div className="stat-sub">
                {summary.protected_request_count} request
                {summary.protected_request_count === 1 ? "" : "s"} quoted, approved, absorbed as
                goodwill, or parked
              </div>
            </div>
            <div className="stat">
              <div className="stat-label">Quoted — open</div>
              <div className="stat-value">{formatCents(summary.quoted_cents)}</div>
              <div className="stat-sub">Awaiting client approval</div>
            </div>
            <div className="stat">
              <div className="stat-label">Client approved</div>
              <div className="stat-value" style={{ color: "var(--green)" }}>
                {formatCents(summary.approved_cents)}
              </div>
              <div className="stat-sub">Won revenue</div>
            </div>
            <div className="stat">
              <div className="stat-label">Absorbed as goodwill</div>
              <div className="stat-value" style={{ color: "var(--violet)" }}>
                {formatCents(summary.absorbed_goodwill_cents)}
              </div>
              <div className="stat-sub">Logged at full list value</div>
            </div>
            <div className="stat">
              <div className="stat-label">Parked for later</div>
              <div className="stat-value" style={{ color: "var(--amber)" }}>
                {formatCents(summary.parked_cents)}
              </div>
              <div className="stat-sub">Still logged at full value</div>
            </div>
            <div className="stat">
              <div className="stat-label">Declined</div>
              <div className="stat-value" style={{ color: "var(--red)" }}>
                {formatCents(summary.declined_cents)}
              </div>
              <div className="stat-sub">Quotes the client turned down</div>
            </div>
          </div>

          <div className="card">
            <div className="card-head">
              <div>
                <span className="section-label">Append-only ledger</span>
                <h2 className="card-title" style={{ marginTop: 3 }}>
                  Latest events
                </h2>
              </div>
              <span className="muted small">
                {tracker.events.length} event{tracker.events.length === 1 ? "" : "s"} · ordered by
                entry number
              </span>
            </div>

            {tracker.events.length === 0 ? (
              <div className="empty">
                <strong>No ledger events yet</strong>
                <p>
                  Try a sample email in the <Link href="/playground">Playground</Link> and make a
                  decision to see revenue appear here.
                </p>
              </div>
            ) : (
              <div className="table-wrap">
                <table className="data">
                  <thead>
                    <tr>
                      <th className="num">Entry</th>
                      <th>When</th>
                      <th>Client / request</th>
                      <th>Event</th>
                      <th className="num">List value</th>
                      <th className="num">Quoted</th>
                      <th className="num">Rush</th>
                      <th>Actor</th>
                      <th>Notes</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tracker.events.map((event) => (
                      <tr key={event.id}>
                        <td className="num mono">#{event.entry_no}</td>
                        <td>{formatDateTime(event.created_at)}</td>
                        <td>
                          <div className="item-name">{event.client_name}</div>
                          <div className="item-sub mono">{event.scope_request_id.slice(0, 8)}</div>
                        </td>
                        <td>
                          <Badge tone={eventTone(event.category)}>{eventLabel(event.event_type)}</Badge>
                        </td>
                        <td className="num">
                          <strong>{formatCents(event.list_value_cents, event.currency)}</strong>
                        </td>
                        <td className="num">{formatCents(event.quoted_cents, event.currency)}</td>
                        <td className="num">{formatCents(event.rush_fee_cents, event.currency)}</td>
                        <td>{event.actor || "—"}</td>
                        <td>
                          <Metadata metadata={event.metadata} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card card-flat">
            <span className="section-label">How the numbers work</span>
            <p className="small muted" style={{ marginTop: 8 }}>
              <strong>List value</strong> is always the full rate-card price, even when the owner
              chooses Absorb as Goodwill or Park for Later. <strong>Revenue protected</strong> sums
              open quotes, approved work, goodwill, and parked requests — a quote that is approved
              moves from quoted to approved without double-counting. Declined quotes stay in the
              ledger but drop out of protected revenue. Follow-up reminders are logged as
              non-value-bearing events.
            </p>
          </div>
        </div>
      ) : null}
    </div>
  );
}
