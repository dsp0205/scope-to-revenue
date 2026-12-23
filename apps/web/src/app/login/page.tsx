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
        <div className="stack-sm">
          <span className="eyebrow">Owner desk</span>
          <h1>Review queue, draft preview, revenue tracker.</h1>
          <p className="muted">
            Sign in with the owner access key. The key stays on the server: the browser only
            receives a signed HttpOnly session cookie.
          </p>
        </div>
        <LoginForm />
        <p className="muted small">
          Running locally with the defaults? The development key is <code>dev-owner-key</code>. Set{" "}
          <code>OWNER_ACCESS_KEY</code> (and <code>SESSION_SECRET</code>) for anything real —
          production refuses the default key.
        </p>
      </div>
    </section>
  );
}
