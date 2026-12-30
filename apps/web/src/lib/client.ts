import type { ApiEnvelope } from "./types";

export interface ClientResult<T> {
  ok: boolean;
  status: number;
  data: T | null;
  error: string | null;
  meta?: Record<string, unknown> | null;
}

export async function apiFetch<T>(url: string, init?: RequestInit): Promise<ClientResult<T>> {
  try {
    const response = await fetch(url, {
      cache: "no-store",
      ...init,
      headers: {
        "Content-Type": "application/json",
        ...(init?.headers ?? {}),
      },
    });
    let payload: unknown = null;
    try {
      payload = await response.json();
    } catch {
      payload = null;
    }
    const envelope = payload as ApiEnvelope<T> | null;
    return {
      ok: response.ok && Boolean(envelope?.success),
      status: response.status,
      data: envelope?.data ?? null,
      error:
        envelope?.error ??
        (response.ok ? null : `Request failed with status ${response.status}.`),
      meta: envelope?.meta ?? null,
    };
  } catch {
    return {
      ok: false,
      status: 0,
      data: null,
      error: "Network error — the free demo API may be waking up. Wait a moment and try again.",
    };
  }
}
