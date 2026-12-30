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
          <span className="eyebrow">Owner desk</span>
          <h1>Welcome back to the desk.</h1>
          <p className="muted small">
            Sign in to review out-of-scope requests, stage draft replies, and track protected
            revenue.
          </p>
        </div>
        <LoginForm />
        <p className="muted small">
          The owner key stays on the server — the browser only receives a signed, HttpOnly session
          cookie.
        </p>
      </div>
    </section>
  );
}
