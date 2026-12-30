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
    title: "Prices are calculated, not guessed",
    body: "Every price and rush fee is computed in code from the signed rate card. AI never does the math.",
  },
  {
    number: "02",
    title: "Nothing is sent to clients",
    body: "Every reply is saved as a draft for the owner to copy and review. There is no auto-send button.",
  },
  {
    number: "03",
    title: "Duplicate emails are ignored",
    body: "Each email has a unique ID that is checked first, so the same request can never be quoted twice.",
  },
  {
    number: "04",
    title: "Unlisted items need a human price",
    body: "If a service is not on the rate card, the demo says so instead of inventing a number.",
  },
];

function friendlyStep(step: string): string {
  if (step.startsWith("Received <")) return "Email received and read";
  if (step.includes("Message-ID newly recorded")) return "Checked the email ID — no duplicate found";
  if (step.includes("Duplicate RFC Message-ID")) return "Duplicate email detected — stopped here";
  if (step.includes("automated-email filter")) return "Checked the sender and message";
  if (step.startsWith("Loaded contract + rate card"))
    return "Matched the client to their contract and rate card";
  if (step.startsWith("Extraction produced")) return "Found the requested items in the email";
  if (step.startsWith("Deterministic pricing"))
    return "Calculated the price in code from the rate card";
  if (step.includes("Staged in Review Queue")) return "Saved for the owner to review — nothing sent";
  return step;
}

export function PlaygroundClient({ authed = false }: { authed?: boolean }) {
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
          Free live demo · sample client: Northstar Coffee
        </span>
        <h1 className="pg-title">
          See what a client’s “quick extra” is <em>really worth.</em>
        </h1>
        <p className="pg-lede">
          Pick a sample client email below. The demo checks it against the contract, calculates the
          exact price, and prepares a reply for the agency owner to review. It takes a few seconds,
          and nothing is ever sent to a real client.
        </p>
      </section>

      <section className="pg-guide" aria-label="How to test the demo">
        <div className="pg-guide-step">
          <span className="pg-guide-num">1</span>
          <div>
            <strong>Pick a sample email</strong>
            <p>Choose one below, or switch to the second tab to write your own.</p>
          </div>
        </div>
        <div className="pg-guide-step">
          <span className="pg-guide-num">2</span>
          <div>
            <strong>Press “Check this request”</strong>
            <p>The demo checks the contract and calculates the price in code.</p>
          </div>
        </div>
        <div className="pg-guide-step">
          <span className="pg-guide-num">3</span>
          <div>
            <strong>Read the result</strong>
            <p>You get the quote, the rate-card match, and the reason for every charge.</p>
          </div>
        </div>
      </section>

      <section className="composer" aria-label="Try a client email">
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
              Sample emails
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
              Write your own email
            </button>
          </div>
          <span className="composer-hint">No sign-in · rate-limited</span>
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
                  Loading sample emails… first load can take up to ~60s while the free demo server
                  wakes up.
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
                  ? "Checking… the first run after idle can take ~30–60s while the free demo server wakes up."
                  : selectedScenario
                    ? "Each run creates a fresh sample request."
                    : "Pick an email above to get started."}
              </span>
              <button
                type="button"
                className="btn btn-primary"
                disabled={!selected || running}
                onClick={() => runScenario(selected)}
              >
                {running ? "Checking…" : "Check this request"}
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
                  Use sample email
                </button>
                {running ? (
                  <span className="muted small">
                    First run after idle can take ~30–60s while the free demo server wakes up.
                  </span>
                ) : null}
              </div>
              <button type="submit" className="btn btn-primary" disabled={running}>
                {running ? "Checking…" : "Check my email"}
              </button>
            </div>
            <p className="composer-note">
              Your email is handled as if it came into the Northstar Coffee demo. Unknown senders
              are flagged for review. This public demo uses simple pattern matching (no AI model):
              known services are priced from the rate card, and anything else is marked{" "}
              <span className="mono">MANUAL_PRICING_REQUIRED</span> so a person can price it.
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
              <h2>What the demo checks every time</h2>
            </div>
            <span className="muted small">Simple rules, applied to every request</span>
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
              <span className="section-label">Your result</span>
              <h2 className="result-title">{resultLabel}</h2>
            </div>
            <div className="row">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setResult(null);
                  setError(null);
                }}
              >
                Try another email
              </button>
              <Link href={authed ? "/queue" : "/login"} className="btn btn-primary btn-sm">
                {authed ? "Open Review Queue →" : "See the owner view →"}
              </Link>
            </div>
          </div>

          <div className="card card-tight">
            <div className="card-head" style={{ marginBottom: 12 }}>
              <div>
                <span className="section-label">What happened</span>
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
                <li key={index}>{friendlyStep(step)}</li>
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
