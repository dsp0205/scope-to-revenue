import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { DemoEntryButton } from "@/components/DemoEntryButton";
import { LoginForm } from "@/components/LoginForm";
import { isOwnerAuthenticated } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Owner demo — Scope & Revenue",
};

export default async function LoginPage() {
  if (await isOwnerAuthenticated()) {
    redirect("/queue");
  }
  return (
    <section className="login-shell">
      <div className="login-card">
        <div className="login-brand">
          <span className="brand-mark" aria-hidden="true">
            S
          </span>
          <span>Scope &amp; Revenue</span>
        </div>
        <div className="stack-sm">
          <span className="eyebrow">Owner demo</span>
          <h1>See the internal side of the demo.</h1>
          <p className="muted small">
            The Playground shows a quote. This is the desk behind it: choose Quote, Absorb, or
            Park, preview the saved reply draft, and watch revenue update.
          </p>
        </div>
        <DemoEntryButton />
        <p className="muted small">
          No access key needed. You enter the shared Northstar Coffee demo workspace as a visitor
          — decisions you make here are visible to other visitors.
        </p>
        <details className="key-login">
          <summary>Have the owner access key?</summary>
          <LoginForm />
        </details>
        <p className="muted small">
          The owner key is only for maintaining the demo (it unlocks Reset demo). No account is
          created, and the browser only receives a signed, HttpOnly session cookie.
        </p>
      </div>
    </section>
  );
}
