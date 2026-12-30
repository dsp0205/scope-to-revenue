import type { Metadata } from "next";
import Link from "next/link";

import { LockIcon, SparklesIcon } from "@/components/Icons";

export const metadata: Metadata = {
  title: "Scope & Revenue — simple scope-to-quote demo",
  description:
    "A working demo that turns out-of-scope client requests into clear quotes: contract check, exact rate-card pricing, owner decision, draft reply, and revenue tracking.",
};

const STEPS = [
  {
    number: "01",
    title: "A client asks for extra work",
    body: "An email arrives with a request outside the signed scope — a landing page by Thursday, a newsletter setup, an extra social post.",
  },
  {
    number: "02",
    title: "The contract and rate card are checked",
    body: "The request is matched to contract clauses and a fixed rate card. Code calculates quantities, rush fees, and totals — no AI guessing.",
  },
  {
    number: "03",
    title: "The owner decides",
    body: "Choose Quote, Absorb as goodwill, or Park for later. Every option still records the full list price in the revenue ledger.",
  },
  {
    number: "04",
    title: "A reply draft is prepared",
    body: "The owner gets a ready-to-review reply saved as a draft. Nothing is sent automatically, and unlisted items need a human price.",
  },
];

const GUARANTEES = [
  {
    number: "01",
    title: "Prices are calculated, not guessed",
    body: "All quotes and rush fees are computed in code from the signed rate card. AI never does the math.",
  },
  {
    number: "02",
    title: "Nothing is sent to clients",
    body: "Replies are stored as drafts for the owner to review and copy. There is no auto-send button anywhere.",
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

export default function HomePage() {
  return (
    <div className="home">
      <section className="home-hero">
        <span className="pg-badge">
          <span className="pg-dot" aria-hidden="true" />
          Live demo project
        </span>
        <h1 className="home-title">
          Turn “one quick extra” into a <span>clear, fair quote.</span>
        </h1>
        <p className="home-lede">
          Scope &amp; Revenue is a working demo of a practical agency workflow: catch an
          out-of-scope request in a client email, check it against the signed contract and rate
          card, calculate the exact price, and prepare a reply for the owner to approve.
        </p>
        <div className="home-actions">
          <Link href="/playground" className="btn btn-primary">
            Try the interactive demo →
          </Link>
          <a href="#how-it-works" className="btn btn-secondary">
            See how it works
          </a>
        </div>
        <p className="home-note">
          No sign-in needed. Uses a sample client, Northstar Coffee, so you can test freely.
        </p>
      </section>

      <section className="home-section" id="how-it-works">
        <div className="home-section-head">
          <span className="eyebrow">How the demo works</span>
          <h2>Four simple steps, all testable in the Playground.</h2>
        </div>
        <ol className="how-grid">
          {STEPS.map((step) => (
            <li className="how-card" key={step.number}>
              <span className="guard-number">{step.number}</span>
              <h3>{step.title}</h3>
              <p>{step.body}</p>
            </li>
          ))}
        </ol>
      </section>

      <section className="home-split" aria-label="Two ways to explore the demo">
        <article className="info-card">
          <div className="info-icon" aria-hidden="true">
            <SparklesIcon size={18} />
          </div>
          <h3>Start with the Playground — no sign-in</h3>
          <p>
            Pick a sample client email, or write your own. You will see the contract check, the
            exact quote in dollars, and the reasons behind it in a few seconds.
          </p>
          <Link href="/playground" className="text-link">
            Open the Playground →
          </Link>
        </article>
        <article className="info-card">
          <div className="info-icon" aria-hidden="true">
            <LockIcon size={18} />
          </div>
          <h3>What is the owner sign-in for?</h3>
          <p>
            The Playground is the public front door. The owner area is the internal desk behind it:
            choose Quote, Absorb, or Park, preview the saved reply draft, and watch revenue update.
            It uses a shared demo key so visitors cannot change demo data by accident. You do not
            need it to try the main workflow.
          </p>
          <Link href="/login" className="text-link">
            Owner sign in →
          </Link>
        </article>
      </section>

      <section className="home-section">
        <div className="home-section-head">
          <span className="eyebrow">Built to be trusted</span>
          <h2>Simple rules that keep every quote fair.</h2>
        </div>
        <div className="guard-grid">
          {GUARANTEES.map((item) => (
            <article className="guard-card" key={item.number}>
              <span className="guard-number">{item.number}</span>
              <h3>{item.title}</h3>
              <p>{item.body}</p>
            </article>
          ))}
        </div>
      </section>

      <section className="home-cta">
        <div>
          <h2>See it work with a sample email.</h2>
          <p>Rush deadline, mismatched sender, unlisted request — pick one and watch the quote appear.</p>
        </div>
        <Link href="/playground" className="btn btn-primary">
          Try the Playground →
        </Link>
      </section>
    </div>
  );
}
