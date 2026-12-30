"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { AuditView } from "@/components/AuditView";
import { SparklesIcon } from "@/components/Icons";
import { apiFetch } from "@/lib/client";
import { formatCents } from "@/lib/format";
import type { ScenarioRunResult, ScenarioSummary } from "@/lib/types";

const SAMPLE_EMAIL = {
  fromName: "Maya Lindqvist",
  fromEmail: "maya@northstarcoffee.example",
  subject: "Need a landing page by Thursday morning - rush?",
  body: "Hi team,\n\nWe just locked in a partner event for this Thursday and need a simple landing page for it. Could it be live by Thursday, September 17 at 9:00 AM ET? I know that's tight - happy to pay a rush fee if that is what it takes.\n\nThanks,\nMaya",
};

const GUARDRAILS = [
  {
    number: "01",
    title: "No AI math",
    body: "The model only extracts line items. Python computes every price and rush fee from the signed rate card.",
  },
  {
    number: "02",
    title: "Draft-only email",
    body: "Replies are stored as drafts in Postgres. There is no auto-send endpoint anywhere in the system.",
  },
  {
    number: "03",
    title: "Strict idempotency",
    body: "The RFC Message-ID is recorded before any extraction call. Duplicate emails stop at the door.",
  },
  {
    number: "04",
    title: "No invented rates",
    body: "Unlisted items are flagged for manual pricing and carry no price until a human sets one.",
  },
];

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
  const resultLabel = result
    ? result.scenario_id === "custom"
      ? "Custom email"
      : (scenarios.find((item) => item.id === result.scenario_id)?.label ?? result.scenario_id)
    : null;

  return (
    <div className="pg">
      <section className="pg-hero">
        <span className="pg-badge">
          <span className="pg-dot" aria-hidden="true" />
          Public playground · Northstar Coffee demo
        </span>
        <h1 className="pg-title">
          What happens when a client asks for <em>one quick extra?</em>
        </h1>
        <p className="pg-lede">
          Send a demo email through the real pipeline: Message-ID dedupe, contract audit,
          deterministic rate-card pricing, and a staged request waiting for the owner’s decision.
          Nothing is ever sent to the client.
        </p>
      </section>

      <section className="composer" aria-label="Run an email through the pipeline">
        <div className="composer-top">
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
          <span className="composer-hint">Demo client only · rate limited</span>
        </div>

        {mode === "scenarios" ? (
          <div className="composer-body">
            {scenariosError ? (
              <div className="alert alert-red">
                <div className="stack-sm">
                  <p style={{ margin: 0 }}>{scenariosError}</p>
                  <div>
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setScenariosReload((current) => current + 1)}
                    >
                      Retry
                    </button>
                  </div>
                </div>
              </div>
            ) : scenarios.length === 0 ? (
              <div className="composer-loading">
                <span className="spinner" aria-hidden="true" />
                <p className="muted small">
                  Loading scenarios… first load can take up to ~60s while the free API server wakes
                  up.
                </p>
              </div>
            ) : (
              <div className="scenario-list">
                {scenarios.map((scenario, index) => (
                  <button
                    key={scenario.id}
                    type="button"
                    aria-pressed={selected === scenario.id}
                    className={`scenario-card ${selected === scenario.id ? "selected" : ""}`}
                    onClick={() => setSelected(scenario.id)}
                  >
                    <span className="scenario-num">{String(index + 1).padStart(2, "0")}</span>
                    <span className="scenario-copy">
                      <strong>{scenario.label}</strong>
                      <p>{scenario.description}</p>
                    </span>
                  </button>
                ))}
              </div>
            )}

            <div className="composer-foot">
              <span className="muted small">
                {running
                  ? "Auditing… first run after idle can take ~30–60s while the free API server wakes up."
                  : selectedScenario
                    ? "Runs use a fresh Message-ID each time."
                    : "Pick a scenario to run."}
              </span>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!selected || running}
                onClick={() => runScenario(selected)}
              >
                {running ? "Auditing…" : "Run scenario through pipeline"}
              </button>
            </div>
          </div>
        ) : (
          <form className="composer-body" onSubmit={runCustom}>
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
            <div className="composer-foot">
              <div className="row">
                <button type="button" className="btn btn-secondary" onClick={fillSample}>
                  Fill sample email
                </button>
                {running ? (
                  <span className="muted small">
                    First run after idle can take ~30–60s while the free API server wakes up.
                  </span>
                ) : null}
              </div>
              <button type="submit" className="btn btn-primary" disabled={running}>
                {running ? "Auditing…" : "Audit this email"}
              </button>
            </div>
            <p className="composer-note">
              Custom emails are forced onto the demo client (Northstar Coffee). Unknown senders are
              flagged as a sender mismatch for owner review. This public demo uses the deterministic
              extractor (no LLM): known items are priced from the rate card and anything else is
              flagged <span className="mono">MANUAL_PRICING_REQUIRED</span>.
            </p>
          </form>
        )}
      </section>

      {error ? (
        <div className="composer-error">
          <div className="alert alert-red" role="alert">
            {error}
          </div>
        </div>
      ) : null}

      {!result ? (
        <section className="get-started">
          <div className="get-started-head">
            <div className="get-started-title">
              <SparklesIcon size={17} />
              <h2>What every run checks</h2>
            </div>
            <span className="muted small">Guardrails applied before any reply is staged</span>
          </div>
          <div className="guard-grid">
            {GUARDRAILS.map((item) => (
              <article className="guard-card" key={item.number}>
                <span className="guard-number">{item.number}</span>
                <h3>{item.title}</h3>
                <p>{item.body}</p>
              </article>
            ))}
          </div>
        </section>
      ) : (
        <section className="result-area run-result" aria-live="polite">
          <div className="result-head">
            <div>
              <span className="section-label">Result</span>
              <h2 className="result-title">{resultLabel}</h2>
            </div>
            <Link href="/queue" className="btn btn-secondary btn-sm">
              Open Review Queue →
            </Link>
          </div>

          <div className="card card-tight">
            <div className="card-head" style={{ marginBottom: 12 }}>
              <div>
                <span className="section-label">Pipeline trace</span>
                <h3 className="card-title" style={{ marginTop: 3 }}>
                  {result.request.total_cents > 0 ? (
                    <>
                      {resultLabel} · {formatCents(result.request.total_cents, result.request.currency)}
                    </>
                  ) : (
                    "Audited — awaiting human pricing"
                  )}
                </h3>
              </div>
              <span className="muted small">
                Request <span className="mono">{result.request.id.slice(0, 8)}</span>
              </span>
            </div>
            <ol className="trace">
              {result.steps.map((step, index) => (
                <li key={index}>{step}</li>
              ))}
            </ol>
          </div>

          <div className="card">
            <AuditView request={result.request} />
          </div>
        </section>
      )}
    </div>
  );
}
