"use client";

import { useState, type FormEvent } from "react";

export function LoginForm() {
  const [accessKey, setAccessKey] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const response = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ accessKey }),
      });
      const payload = (await response.json().catch(() => null)) as
        | { success?: boolean; error?: string | null }
        | null;
      if (response.ok && payload?.success) {
        // Full navigation so the server layout sees the new HttpOnly cookie.
        window.location.assign("/queue");
        return;
      }
      setError(payload?.error ?? "Sign-in failed. Check the demo access key.");
    } catch {
      setError("Network error — the free demo server may be waking up. Please try again.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form className="stack" onSubmit={handleSubmit}>
      <div className="field">
        <label htmlFor="owner-key">Owner access key</label>
        <input
          id="owner-key"
          className="input"
          type="password"
          autoComplete="current-password"
          required
          value={accessKey}
          onChange={(event) => setAccessKey(event.target.value)}
          placeholder="Enter the demo access key"
          maxLength={512}
        />
      </div>
      {error ? (
        <div className="alert alert-red" role="alert">
          {error}
        </div>
      ) : null}
      <button type="submit" className="btn btn-secondary" disabled={loading || !accessKey.trim()}>
        {loading ? "Checking…" : "Sign in with owner key"}
      </button>
    </form>
  );
}
