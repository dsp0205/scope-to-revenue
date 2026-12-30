import type { Metadata } from "next";
import { redirect } from "next/navigation";

import { LoginForm } from "@/components/LoginForm";
import { isOwnerAuthenticated } from "@/lib/auth";

export const metadata: Metadata = {
  title: "Owner sign in — Scope & Revenue",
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
          <span className="eyebrow">Owner demo area</span>
          <h1>See the internal side of the demo.</h1>
          <p className="muted small">
            The Playground already shows the public workflow — checking an email and calculating a
            quote. Signing in unlocks the owner’s desk behind it: making a decision, previewing the
            saved reply draft, and tracking revenue.
          </p>
        </div>
        <LoginForm />
        <p className="muted small">
          This is a demo gate, not a customer account. It keeps visitors from changing the demo
          data by accident. You do not need it to try the Playground.
        </p>
        <p className="muted small">
          The access key is checked on the server — your browser only receives a signed session
          cookie.
        </p>
      </div>
    </section>
  );
}
