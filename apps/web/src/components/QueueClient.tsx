"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Badge } from "@/components/Badge";
import { apiFetch } from "@/lib/client";
import { formatCents, formatDateTime, statusLabel, statusTone } from "@/lib/format";
import type { DispatchResult, ScopeRequest } from "@/lib/types";

const TABS: { label: string; value: string }[] = [
  { label: "Needs decision", value: "pending_decision" },
  { label: "Draft staged", value: "draft_staged" },
  { label: "Awaiting client", value: "awaiting_client" },
  { label: "Approved", value: "client_approved" },
  { label: "Declined", value: "client_declined" },
  { label: "All", value: "all" },
];

export function QueueClient({ canReset = false }: { canReset?: boolean }) {
  const [tab, setTab] = useState("pending_decision");
  const [requests, setRequests] = useState<ScopeRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (status: string) => {
    setLoading(true);
    setError(null);
    const query = status === "all" ? "" : `?status=${encodeURIComponent(status)}`;
    const response = await apiFetch<ScopeRequest[]>(`/api/web/requests${query}`);
    if (response.status === 401) {
      setError("Your owner session expired. Sign in again to view the queue.");
      setRequests([]);
      setLoading(false);
      return;
    }
    if (!response.ok || !response.data) {
      setError(response.error ?? "Could not load the review queue.");
      setRequests([]);
      setLoading(false);
      return;
    }
    setRequests(response.data);
    setLoading(false);
  }, []);

  useEffect(() => {
    void load(tab);
  }, [tab, load]);

  async function dispatchReminders() {
    setBusy(true);
    setNotice(null);
    setError(null);
    const response = await apiFetch<DispatchResult>("/api/web/reminders/dispatch", {
      method: "POST",
      body: "{}",
    });
    setBusy(false);
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok || !response.data) {
      setError(response.error ?? "Could not dispatch due follow-ups.");
      return;
    }
    setNotice(
      response.data.reminded === 0
        ? "No follow-ups are due right now."
        : `Staged ${response.data.reminded} due follow-up draft(s).`,
    );
    void load(tab);
  }

  async function resetDemo() {
    if (!window.confirm("Delete all requests, drafts, and ledger rows? Seed contracts and rate card stay.")) {
      return;
    }
    setBusy(true);
    setNotice(null);
    setError(null);
    const response = await apiFetch<{ reset: boolean; deleted_requests: number }>(
      "/api/web/admin/reset-demo",
      { method: "POST", body: "{}" },
    );
    setBusy(false);
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok || !response.data) {
      setError(response.error ?? "Reset failed.");
      return;
    }
    setNotice(`Demo reset — deleted ${response.data.deleted_requests} request(s).`);
    void load(tab);
  }

  return (
    <div>
      <div className="page-head">
        <div className="page-head-copy">
          <span className="eyebrow">Review queue</span>
          <h1 className="page-title">Every extra request, before it slips through.</h1>
          <p className="lede">
            Each request below has already been checked against the contract and priced from the
            rate card. Pick one to quote it, absorb it as goodwill, or park it for later.
          </p>
        </div>
        <div className="head-actions">
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void load(tab)}
            disabled={loading || busy}
          >
            Refresh
          </button>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => void dispatchReminders()}
            disabled={busy}
          >
            Dispatch due follow-ups
          </button>
          {canReset ? (
            <button
              type="button"
              className="btn btn-danger"
              onClick={() => void resetDemo()}
              disabled={busy}
            >
              Reset demo
            </button>
          ) : null}
        </div>
      </div>

      <div className="tabs" role="tablist" aria-label="Queue status filter">
        {TABS.map((item) => (
          <button
            key={item.value}
            type="button"
            role="tab"
            aria-selected={tab === item.value}
            className={`tab ${tab === item.value ? "active" : ""}`}
            onClick={() => {
              setTab(item.value);
              setNotice(null);
            }}
          >
            {item.label}
          </button>
        ))}
      </div>

      {notice ? (
        <div className="alert alert-green" style={{ marginBottom: 16 }}>
          {notice}
        </div>
      ) : null}
      {error ? (
        <div className="alert alert-red" role="alert" style={{ marginBottom: 16 }}>
          {error}{" "}
          {error.includes("session") ? (
            <Link href="/login" style={{ textDecoration: "underline" }}>
              Sign in
            </Link>
          ) : null}
        </div>
      ) : null}

      {loading ? (
        <div className="empty">Loading the queue…</div>
      ) : requests.length === 0 ? (
        <div className="empty">
          <strong>Nothing in this view</strong>
          <p>
            Try another tab, or try a sample email in the{" "}
            <Link href="/playground">Playground</Link> to create a new request.
          </p>
        </div>
      ) : (
        <div className="queue-list">
          {requests.map((request) => (
            <article className="queue-card" key={request.id}>
              <div className="queue-main">
                <div className="flag-row">
                  <Badge tone={statusTone(request.status)}>{statusLabel(request.status)}</Badge>
                  {request.is_demo ? <Badge tone="neutral">Demo client</Badge> : null}
                  {request.sender_mismatch ? <Badge tone="red">Sender mismatch</Badge> : null}
                  {request.has_manual_items ? <Badge tone="red">Needs manual price</Badge> : null}
                  {request.rush_applied ? <Badge tone="amber">Rush fee</Badge> : null}
                </div>
                <h2 className="queue-title">
                  <Link href={`/requests/${request.id}`}>
                    {request.summary || request.email_subject || "Untitled request"}
                  </Link>
                </h2>
                <div className="queue-meta">
                  <span>
                    {request.client_name} · {request.contract_title}
                  </span>
                  <span>
                    From {request.email_from_name || request.email_from} ·{" "}
                    {request.email_subject || "(no subject)"}
                  </span>
                  <span>Audited {formatDateTime(request.created_at)}</span>
                </div>
              </div>
              <div className="queue-money">
                <strong>{formatCents(request.total_cents, request.currency)}</strong>
                <span>
                  {request.decision ? `Decision: ${request.decision}` : "Awaiting owner decision"}
                </span>
              </div>
              <Link href={`/requests/${request.id}`} className="btn btn-primary btn-sm">
                Review &amp; decide →
              </Link>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
