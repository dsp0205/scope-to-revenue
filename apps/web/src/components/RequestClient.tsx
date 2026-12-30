"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { AuditView } from "@/components/AuditView";
import { Badge } from "@/components/Badge";
import { apiFetch } from "@/lib/client";
import {
  decisionLabel,
  formatCents,
  formatDateTime,
  isDecidable,
  parseDollarsToCents,
  statusLabel,
  statusTone,
} from "@/lib/format";
import type {
  AppMeta,
  Decision,
  DecisionResult,
  ReminderResult,
  RevenueSummary,
  ScopeRequest,
} from "@/lib/types";

const DECISIONS: { value: Decision; label: string; hint: string }[] = [
  { value: "quote", label: "Quote", hint: "Send a quote at the exact list price." },
  { value: "absorb", label: "Absorb as Goodwill", hint: "No charge; full list value is still logged." },
  { value: "park", label: "Park for Later", hint: "Defer to next month; full list value is logged." },
];

export function RequestClient({ requestId }: { requestId: string }) {
  const [request, setRequest] = useState<ScopeRequest | null>(null);
  const [meta, setMeta] = useState<AppMeta | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [decision, setDecision] = useState<Decision>("quote");
  const [manualPrices, setManualPrices] = useState<Record<string, string>>({});
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [revenue, setRevenue] = useState<RevenueSummary | null>(null);
  const [copied, setCopied] = useState(false);

  const refresh = useCallback(async () => {
    const response = await apiFetch<ScopeRequest>(`/api/web/requests/${requestId}`);
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (response.ok && response.data) {
      setRequest(response.data);
    }
  }, [requestId]);

  useEffect(() => {
    let active = true;
    async function load() {
      const [requestResponse, metaResponse] = await Promise.all([
        apiFetch<ScopeRequest>(`/api/web/requests/${requestId}`),
        apiFetch<AppMeta>("/api/web/meta"),
      ]);
      if (!active) return;
      if (requestResponse.status === 401) {
        window.location.assign("/login");
        return;
      }
      if (!requestResponse.ok || !requestResponse.data) {
        setError(requestResponse.error ?? "Scope request not found.");
        setLoading(false);
        return;
      }
      setRequest(requestResponse.data);
      if (metaResponse.ok && metaResponse.data) {
        setMeta(metaResponse.data);
      }
      setLoading(false);
    }
    void load();
    return () => {
      active = false;
    };
  }, [requestId]);

  const manualItems = request
    ? request.items.filter((item) => item.pricing_status === "manual_pricing_required")
    : [];
  const decidable = request ? isDecidable(request.status) : false;

  async function submitDecision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!request) return;
    setActionError(null);
    setSuccessMsg(null);

    const manualPayload: Record<string, number> = {};
    for (const item of manualItems) {
      const raw = manualPrices[item.id] ?? "";
      const cents = parseDollarsToCents(raw);
      if (cents === null) {
        setActionError(
          `Enter a valid dollar amount for “${item.description}” (for example 600 or 600.50).`,
        );
        return;
      }
      manualPayload[item.id] = cents;
    }

    setSubmitting(true);
    const response = await apiFetch<DecisionResult>(
      `/api/web/requests/${request.id}/decision`,
      {
        method: "POST",
        body: JSON.stringify({
          decision,
          manual_prices: manualPayload,
          note: note.trim() || null,
        }),
      },
    );
    setSubmitting(false);
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok || !response.data) {
      setActionError(response.error ?? "Could not stage the decision.");
      return;
    }
    setRequest(response.data.request);
    setRevenue(response.data.revenue);
    setSuccessMsg(
      `“${decisionLabel(decision)}” recorded and draft staged. Nothing was sent to the client.`,
    );
    setManualPrices({});
    setNote("");
  }

  async function handleClientResponse(response: "approved" | "declined") {
    if (!request) return;
    setBusyAction(response);
    setActionError(null);
    setSuccessMsg(null);
    const result = await apiFetch<ScopeRequest>(
      `/api/web/requests/${request.id}/client-response`,
      {
        method: "POST",
        body: JSON.stringify({ response }),
      },
    );
    setBusyAction(null);
    if (result.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!result.ok || !result.data) {
      setActionError(result.error ?? "Could not record the client response.");
      return;
    }
    setRequest(result.data);
    setSuccessMsg(
      response === "approved"
        ? "Simulated client approval recorded. Revenue Tracker updated."
        : "Simulated client decline recorded. The quote is no longer counted as protected.",
    );
  }

  async function stageReminder() {
    if (!request) return;
    setBusyAction("reminder");
    setActionError(null);
    setSuccessMsg(null);
    const result = await apiFetch<ReminderResult>(`/api/web/requests/${request.id}/reminder`, {
      method: "POST",
      body: "{}",
    });
    setBusyAction(null);
    if (result.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!result.ok || !result.data) {
      setActionError(result.error ?? "Could not stage the follow-up.");
      return;
    }
    if (result.data.reminded) {
      setSuccessMsg("Follow-up reply saved as a draft for your review.");
      await refresh();
    } else {
      setSuccessMsg(result.data.reason ?? "Follow-up was not staged.");
    }
  }

  async function copyDraft() {
    if (!request?.draft_body) return;
    const text = `${request.draft_subject ?? ""}\n\n${request.draft_body}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setActionError("Clipboard is unavailable in this browser — select the draft text manually.");
    }
  }

  if (loading) {
    return <div className="empty">Loading request…</div>;
  }

  if (error || !request) {
    return (
      <div className="stack">
        <Link href="/queue" className="breadcrumb">
          ← Back to Review Queue
        </Link>
        <div className="alert alert-red" role="alert">
          {error ?? "Scope request not found."}
        </div>
      </div>
    );
  }

  const isQuote = request.decision === "quote";
  const canFollowUp = isQuote && request.status === "draft_staged";
  const canSimulateClient =
    isQuote && (request.status === "draft_staged" || request.status === "awaiting_client");

  return (
    <div>
      <Link href="/queue" className="breadcrumb">
        ← Back to Review Queue
      </Link>

      <div className="page-head">
        <div className="page-head-copy">
          <span className="eyebrow">
            {request.client_name} · {request.is_demo ? "demo client" : "client"}
          </span>
          <h1 className="page-title">{request.summary || "Scope request"}</h1>
          <p className="lede">
            {request.contract_title} · From {request.email_from_name || request.email_from} ·{" "}
            {formatDateTime(request.email_received_at)}
          </p>
        </div>
        <div className="flag-row">
          <Badge tone={statusTone(request.status)}>{statusLabel(request.status)}</Badge>
          {request.decision ? <Badge tone="blue">{decisionLabel(request.decision)}</Badge> : null}
        </div>
      </div>

      {successMsg ? (
        <div className="alert alert-green" role="status" style={{ marginBottom: 14 }}>
          {successMsg}
        </div>
      ) : null}
      {actionError ? (
        <div className="alert alert-red" role="alert" style={{ marginBottom: 14 }}>
          {actionError}
        </div>
      ) : null}

      <div className="card">
        <AuditView request={request} defaultEmailOpen />
      </div>

      <div className="detail-grid">
        <section className="card">
          <div className="card-head">
            <div>
              <span className="section-label">Owner decision</span>
              <h2 className="card-title" style={{ marginTop: 3 }}>
                {decidable ? "What should we do with this request?" : "Decision recorded"}
              </h2>
            </div>
          </div>

          {decidable ? (
            <form className="stack" onSubmit={submitDecision}>
              <div className="decision-options" role="radiogroup" aria-label="Decision">
                {DECISIONS.map((option) => (
                  <label
                    key={option.value}
                    className={`decision-option ${decision === option.value ? "selected" : ""}`}
                  >
                    <input
                      type="radio"
                      name="decision"
                      value={option.value}
                      checked={decision === option.value}
                      onChange={() => setDecision(option.value)}
                    />
                    <strong>{option.label}</strong>
                    <span>{option.hint}</span>
                  </label>
                ))}
              </div>

              {manualItems.length > 0 ? (
                <div className="stack-sm">
                  <div className="alert alert-amber">
                    <div>
                      <strong>Unlisted items need a human price.</strong> The rate card has no match
                      for {manualItems.length === 1 ? "this item" : "these items"}. Set the list
                      price below (required for every decision so the full value is logged).
                    </div>
                  </div>
                  {manualItems.map((item) => (
                    <div className="manual-price-row" key={item.id}>
                      <div>
                        <div className="item-name">{item.description}</div>
                        <div className="item-sub">
                          Qty {item.quantity} · no rate-card SKU
                        </div>
                      </div>
                      <div className="field">
                        <label htmlFor={`manual-${item.id}`}>Unit price (USD)</label>
                        <input
                          id={`manual-${item.id}`}
                          className="input"
                          inputMode="decimal"
                          required
                          placeholder="0.00"
                          value={manualPrices[item.id] ?? ""}
                          onChange={(event) =>
                            setManualPrices((current) => ({
                              ...current,
                              [item.id]: event.target.value,
                            }))
                          }
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : null}

              <div className="field">
                <label htmlFor="decision-note">Internal note (optional, stored on the ledger)</label>
                <textarea
                  id="decision-note"
                  className="textarea"
                  style={{ minHeight: 76 }}
                  value={note}
                  onChange={(event) => setNote(event.target.value)}
                  placeholder="e.g. Rush approved by owner. Revisit for October planning."
                  maxLength={1000}
                />
              </div>

              <div className="row">
                <button type="submit" className="btn btn-primary" disabled={submitting}>
                  {submitting ? "Staging draft…" : `Stage ${decision} draft`}
                </button>
                <span className="muted small">
                  This saves a reply draft for you to review — nothing is emailed.
                </span>
              </div>
            </form>
          ) : (
            <div className="stack">
              <div className="stack-sm">
                <p>
                  <strong>{decisionLabel(request.decision)}</strong>
                  {request.decided_by ? ` by ${request.decided_by}` : ""}
                  {request.decided_at ? ` · ${formatDateTime(request.decided_at)}` : ""}
                </p>
                <p className="muted small">
                  {request.status === "client_approved"
                    ? "The client approved the quote. The full value is counted as approved revenue."
                    : request.status === "client_declined"
                      ? "The client declined. The quote is logged but no longer counted as protected revenue."
                      : request.decision === "quote"
                        ? "The draft is ready — copy it into your email client, or simulate the client reply below."
                        : request.decision === "absorb"
                          ? "This request was absorbed as goodwill. The full list value is logged in the ledger."
                          : "This request is parked for next month. The full list value is logged in the ledger."}
                </p>
              </div>
            </div>
          )}

          {revenue ? (
            <div className="totals" style={{ marginTop: 16 }}>
              <div className="total-row">
                <span>Revenue protected (all requests)</span>
                <strong>{formatCents(revenue.revenue_protected_cents)}</strong>
              </div>
              <div className="total-row">
                <span>Quoted · Approved</span>
                <span>
                  {formatCents(revenue.quoted_cents)} · {formatCents(revenue.approved_cents)}
                </span>
              </div>
              <div className="total-row">
                <span>Goodwill absorbed · Parked</span>
                <span>
                  {formatCents(revenue.absorbed_goodwill_cents)} · {formatCents(revenue.parked_cents)}
                </span>
              </div>
            </div>
          ) : null}

          {meta?.draft_only ? (
            <p className="math-note" style={{ marginTop: 12 }}>
              Configured agency: {meta.agency_name} · extraction: {meta.llm_mode} · email provider:{" "}
              {meta.email_provider}.
            </p>
          ) : null}
        </section>

        <section className="card">
          <div className="card-head">
            <div>
              <span className="section-label">Draft preview</span>
              <h2 className="card-title" style={{ marginTop: 3 }}>
                Staged reply
              </h2>
            </div>
            {request.draft_body ? (
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => void copyDraft()}>
                {copied ? "Copied ✓" : "Copy draft"}
              </button>
            ) : null}
          </div>

          {!request.draft_body ? (
            <div className="empty" style={{ padding: "28px 18px" }}>
              <strong>No draft yet</strong>
              <p>Choose Quote, Absorb, or Park to stage a reply here.</p>
            </div>
          ) : (
            <div className="stack">
              <div className="draft-banner">
                <span aria-hidden="true">✉</span>
                Draft only — saved for your review. Never sent automatically.
              </div>
              <div className="stack-sm">
                <span className="section-label">Subject</span>
                <div className="draft-subject">{request.draft_subject || "(no subject)"}</div>
              </div>
              <div className="stack-sm">
                <span className="section-label">Body</span>
                <pre className="draft-body">{request.draft_body}</pre>
              </div>

              <div className="status-line">
                <span>
                  <strong>Staged:</strong> {formatDateTime(request.draft_staged_at)}
                </span>
                {request.reminder_sent_at ? (
                  <span>
                    <strong>Follow-up staged:</strong> {formatDateTime(request.reminder_sent_at)}
                  </span>
                ) : request.reminder_due_at ? (
                  <span>
                    <strong>Follow-up due:</strong> {formatDateTime(request.reminder_due_at)}
                  </span>
                ) : null}
                {request.workflow_id ? (
                  <span>
                    <strong>Workflow:</strong> <span className="mono">{request.workflow_id}</span>
                  </span>
                ) : null}
              </div>

              {canFollowUp ? (
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => void stageReminder()}
                    disabled={busyAction === "reminder"}
                  >
                    {busyAction === "reminder" ? "Staging…" : "Stage 48-hour follow-up now"}
                  </button>
                  <span className="muted small">
                    Normally fires automatically after 48 hours; this stages it immediately.
                  </span>
                </div>
              ) : null}

              {canSimulateClient ? (
                <div className="card card-flat card-tight stack-sm">
                  <span className="section-label">Simulate client reply (demo)</span>
                  <div className="row">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={() => void handleClientResponse("approved")}
                      disabled={busyAction !== null}
                    >
                      {busyAction === "approved" ? "Recording…" : "Client approved"}
                    </button>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => void handleClientResponse("declined")}
                      disabled={busyAction !== null}
                    >
                      {busyAction === "declined" ? "Recording…" : "Client declined"}
                    </button>
                  </div>
                  <p className="muted small">
                    Records the client’s reply in `revenue_log`. Approved quotes count as approved
                    revenue; declined quotes stay logged but leave protected revenue.
                  </p>
                </div>
              ) : null}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
