"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { AuditView } from "@/components/AuditView";
import { apiFetch } from "@/lib/client";
import { formatCents } from "@/lib/format";
import type { ScenarioRunResult, ScenarioSummary } from "@/lib/types";

const SAMPLE_EMAIL = {
  fromName: "Maya Lindqvist",
  fromEmail: "maya@northstarcoffee.example",
  subject: "Need a landing page by Thursday morning - rush?",
  body: "Hi team,\n\nWe just locked in a partner event for this Thursday and need a simple landing page for it. Could it be live by Thursday, September 17 at 9:00 AM ET? I know that's tight - happy to pay a rush fee if that is what it takes.\n\nThanks,\nMaya",
};

export function PlaygroundClient() {
  const [scenarios, setScenarios] = useState<ScenarioSummary[]>([]);
  const [scenariosError, setScenariosError] = useState<string | null>(null);
  const [scenariosReload, setScenariosReload] = useState(0);
  const [mode, setMode] = useState<"scenarios" | "custom">("scenarios");
  const [selected, setSelected] = useState<string>("");
  const [fromName, setFromName] = useState("");
  const [fromEmail, setFromEmail] = useState("");
  const [subject, setSubject] = useState("");
  const [bodyText, setBodyText] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<ScenarioRunResult | null>(null);

  useEffect(() => {
    let active = true;
    setScenariosError(null);
    void apiFetch<ScenarioSummary[]>("/api/web/scenarios").then((response) => {
      if (!active) return;
      const items = response.data;
      if (response.ok && items) {
        setScenarios(items);
        setSelected((current) => current || items[0]?.id || "");
      } else {
        setScenariosError(response.error ?? "Could not load scenarios.");
      }
    });
    return () => {
      active = false;
    };
  }, [scenariosReload]);

  async function runScenario(scenarioId: string) {
    setRunning(true);
    setError(null);
    const response = await apiFetch<ScenarioRunResult>("/api/web/playground/run", {
      method: "POST",
      body: JSON.stringify({ scenario_id: scenarioId }),
    });
    setRunning(false);
    if (!response.ok || !response.data) {
      setError(
        response.status === 429
          ? "Playground rate limit reached — wait a minute and try again."
          : (response.error ?? "Scenario run failed."),
      );
      return;
    }
    setResult(response.data);
  }

  async function runCustom(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!fromEmail.trim() || !bodyText.trim()) {
      setError("Enter a sender email and a message body.");
      return;
    }
    setRunning(true);
    setError(null);
    const response = await apiFetch<ScenarioRunResult>("/api/web/playground/run", {
      method: "POST",
      body: JSON.stringify({
        email: {
          from_name: fromName.trim() || null,
          from_email: fromEmail.trim(),
          subject: subject.trim(),
          body_text: bodyText.trim(),
        },
      }),
    });
    setRunning(false);
    if (!response.ok || !response.data) {
      setError(
        response.status === 429
          ? "Playground rate limit reached — wait a minute and try again."
          : (response.error ?? "Custom email run failed."),
      );
      return;
    }
    setResult(response.data);
  }

  function fillSample() {
    setFromName(SAMPLE_EMAIL.fromName);
    setFromEmail(SAMPLE_EMAIL.fromEmail);
    setSubject(SAMPLE_EMAIL.subject);
    setBodyText(SAMPLE_EMAIL.body);
    setError(null);
  }

  const selectedScenario = scenarios.find((item) => item.id === selected);

  return (
    <div className="stack" style={{ gap: 28 }}>
      <div className="page-head">
        <div className="page-head-copy">
          <span className="eyebrow">Public playground · demo client</span>
          <h1 className="page-title">What happens when a client asks for “one quick extra”?</h1>
          <p className="lede">
            Send a demo email (or a custom one) through the real pipeline: Message-ID dedupe,
            contract audit, deterministic rate-card pricing, and a staged request waiting for the
            owner’s decision. Nothing is ever sent to the client.
          </p>
        </div>
        <div className="flag-row">
          <span className="badge badge-green">Northstar Coffee demo only</span>
          <span className="badge badge-neutral">Rate limited</span>
        </div>
      </div>

      <div className="playground-grid">
        <div className="stack">
          <div className="card">
            <div className="card-head">
              <div className="segmented" role="tablist" aria-label="Email source">
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === "scenarios"}
                  className={mode === "scenarios" ? "active" : ""}
                  onClick={() => {
                    setMode("scenarios");
                    setError(null);
                  }}
                >
                  Golden scenarios
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={mode === "custom"}
                  className={mode === "custom" ? "active" : ""}
                  onClick={() => {
                    setMode("custom");
                    setError(null);
                  }}
                >
                  Write your own
                </button>
              </div>
            </div>

            {mode === "scenarios" ? (
              <div className="stack">
                {scenariosError ? (
                  <div className="alert alert-red">
                    <p style={{ margin: 0 }}>{scenariosError}</p>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      style={{ marginTop: 8 }}
                      onClick={() => setScenariosReload((current) => current + 1)}
                    >
                      Retry
                    </button>
                  </div>
                ) : scenarios.length === 0 ? (
                  <p className="muted small">
                    Loading scenarios… (first load can take up to ~60s while the free API server
                    wakes up)
                  </p>
                ) : (
                  <div className="scenario-list">
                    {scenarios.map((scenario, index) => (
                      <button
                        key={scenario.id}
                        type="button"
                        className={`scenario-card ${selected === scenario.id ? "selected" : ""}`}
                        onClick={() => setSelected(scenario.id)}
                      >
                        <span className="scenario-num">{String(index + 1).padStart(2, "0")}</span>
                        <span>
                          <strong>{scenario.label}</strong>
                          <p>{scenario.description}</p>
                        </span>
                      </button>
                    ))}
                  </div>
                )}
                <div className="row">
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!selected || running}
                    onClick={() => runScenario(selected)}
                  >
                    {running ? "Auditing…" : "Run scenario through pipeline"}
                  </button>
                  {selectedScenario ? (
                    <span className="muted small">Runs use a fresh Message-ID each time.</span>
                  ) : null}
                </div>
                {running ? (
                  <p className="muted small">
                    First run after idle can take ~30–60s while the free API server wakes up.
                  </p>
                ) : null}
              </div>
            ) : (
              <form className="stack" onSubmit={runCustom}>
                <div className="form-grid">
                  <div className="field">
                    <label htmlFor="pg-from-name">From name</label>
                    <input
                      id="pg-from-name"
                      className="input"
                      value={fromName}
                      onChange={(event) => setFromName(event.target.value)}
                      placeholder="Maya Lindqvist"
                      maxLength={200}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="pg-from-email">From email</label>
                    <input
                      id="pg-from-email"
                      className="input"
                      type="email"
                      required
                      value={fromEmail}
                      onChange={(event) => setFromEmail(event.target.value)}
                      placeholder="someone@example.com"
                      maxLength={320}
                    />
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="pg-subject">Subject</label>
                  <input
                    id="pg-subject"
                    className="input"
                    value={subject}
                    onChange={(event) => setSubject(event.target.value)}
                    placeholder="Quick question about our website"
                    maxLength={500}
                  />
                </div>
                <div className="field">
                  <label htmlFor="pg-body">Email body</label>
                  <textarea
                    id="pg-body"
                    className="textarea"
                    required
                    value={bodyText}
                    onChange={(event) => setBodyText(event.target.value)}
                    placeholder="Hi team, could you also build a landing page for our spring menu?"
                    maxLength={20000}
                  />
                </div>
                <div className="row">
                  <button type="submit" className="btn btn-primary" disabled={running}>
                    {running ? "Auditing…" : "Audit this email"}
                  </button>
                  <button type="button" className="btn btn-secondary" onClick={fillSample}>
                    Fill sample email
                  </button>
                </div>
                {running ? (
                  <p className="muted small">
                    First run after idle can take ~30–60s while the free API server wakes up.
                  </p>
                ) : null}
                <p className="muted small">
                  Custom emails are forced onto the demo client (Northstar Coffee). Unknown senders
                  are flagged as a sender mismatch for owner review. This public demo uses the
                  deterministic extractor (no LLM): known items are priced from the rate card and
                  anything else is flagged <span className="mono">MANUAL_PRICING_REQUIRED</span>.
                </p>
              </form>
            )}
          </div>

          <div className="card card-flat">
            <span className="section-label">Guardrails on every run</span>
            <ul className="stack-sm" style={{ margin: "10px 0 0", paddingLeft: 18 }}>
              <li className="small">
                <strong>No AI math.</strong> The model only extracts line items; Python computes every
                price and rush fee from the signed rate card.
              </li>
              <li className="small">
                <strong>Draft-only email.</strong> Replies are stored as drafts in Postgres. There is
                no auto-send endpoint.
              </li>
              <li className="small">
                <strong>Strict idempotency.</strong> The RFC Message-ID is recorded before any
                extraction call; duplicates stop at the door.
              </li>
              <li className="small">
                <strong>No invented rates.</strong> Unlisted items are flagged for manual pricing and
                carry no price.
              </li>
            </ul>
          </div>
        </div>

        <div className="stack">
          {error ? (
            <div className="alert alert-red" role="alert">
              {error}
            </div>
          ) : null}

          {!result ? (
            <div className="empty">
              <strong>The desk is ready</strong>
              <p>
                Pick a golden scenario or write a custom email. You will see the audit trail,
                cited contract clauses, line items and the exact integer-cent total.
              </p>
            </div>
          ) : (
            <div className="stack run-result">
              <div className="card card-tight">
                <div className="card-head" style={{ marginBottom: 12 }}>
                  <div>
                    <span className="section-label">Pipeline trace</span>
                    <h3 className="card-title" style={{ marginTop: 3 }}>
                      {result.request.total_cents > 0 ? (
                        <>
                          {result.scenario_id === "custom" ? "Custom email" : result.scenario_id} ·{" "}
                          {formatCents(result.request.total_cents, result.request.currency)}
                        </>
                      ) : (
                        "Audited — awaiting human pricing"
                      )}
                    </h3>
                  </div>
                  <Link href={`/queue`} className="btn btn-secondary btn-sm">
                    Open Review Queue →
                  </Link>
                </div>
                <ol className="trace">
                  {result.steps.map((step, index) => (
                    <li key={index}>{step}</li>
                  ))}
                </ol>
                <p className="muted small" style={{ marginTop: 10 }}>
                  Request ID <span className="mono">{result.request.id}</span>
                </p>
              </div>

              <div className="card">
                <AuditView request={result.request} />
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
