"use client";

import { useState } from "react";

export function DemoEntryButton() {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function enterDemo() {
    setLoading(true);
    setError(null);
    try {
      const response = await fetch("/api/auth/demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      const payload = (await response.json().catch(() => null)) as
        | { success?: boolean; error?: string | null }
        | null;
      if (response.ok && payload?.success) {
        window.location.assign("/queue");
        return;
      }
      setError(payload?.error ?? "Could not open the demo. Please try again.");
    } catch {
      setError("Network error — please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="stack-sm">
      <button
        type="button"
        className="btn btn-primary btn-block"
        disabled={loading}
        onClick={() => void enterDemo()}
      >
        {loading ? "Opening the demo…" : "Open the owner demo — no key needed"}
      </button>
      {error ? (
        <div className="alert alert-red" role="alert">
          {error}
        </div>
      ) : null}
    </div>
  );
}
