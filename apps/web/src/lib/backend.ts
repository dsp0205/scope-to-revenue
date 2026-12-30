// Server-only proxy helpers. Browser clients only talk to Next.js route
// handlers; those handlers attach the owner key server-side when needed.

import { NextResponse } from "next/server";
import { backendUrl, getSessionRole, ownerAccessKey } from "./auth";

export interface ProxyResult {
  status: number;
  payload: unknown;
  retryAfter?: string | null;
}

// Render free instances can take ~30-60s to wake from idle; keep the server-side
// fetch under the route's 60s maxDuration while giving the backend room to start.
const BACKEND_TIMEOUT_MS = 55_000;

function errorEnvelope(message: string): Record<string, unknown> {
  return { success: false, data: null, error: message };
}

export async function callBackend(
  path: string,
  options: {
    method?: "GET" | "POST";
    body?: string | null;
    headers?: Record<string, string>;
    owner?: boolean;
    accessKey?: string;
  } = {},
): Promise<ProxyResult> {
  const method = options.method ?? "GET";
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  if (options.body !== undefined && options.body !== null) {
    headers["Content-Type"] = headers["Content-Type"] ?? "application/json";
  }
  if (options.owner) {
    headers.Authorization = `Bearer ${options.accessKey ?? ownerAccessKey()}`;
  }
  try {
    const response = await fetch(`${backendUrl()}${path}`, {
      method,
      headers,
      body: options.body ?? undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(BACKEND_TIMEOUT_MS),
    });
    const text = await response.text();
    let payload: unknown;
    try {
      payload = text ? JSON.parse(text) : errorEnvelope("empty backend response");
    } catch {
      payload = errorEnvelope("backend returned a non-JSON response");
    }
    return {
      status: response.status,
      payload,
      retryAfter: response.headers.get("retry-after"),
    };
  } catch (error) {
    const reason =
      error instanceof DOMException && error.name === "TimeoutError"
        ? "The demo API is still waking up. Wait a few seconds and try again."
        : "The demo API is unavailable right now. Try again shortly.";
    return { status: 502, payload: errorEnvelope(reason) };
  }
}

export function toResponse(result: ProxyResult): NextResponse {
  const headers: Record<string, string> = { "Cache-Control": "no-store" };
  if (result.retryAfter) {
    headers["Retry-After"] = result.retryAfter;
  }
  return NextResponse.json(result.payload, { status: result.status, headers });
}

export function unauthorized(): NextResponse {
  return NextResponse.json(errorEnvelope("owner session required"), { status: 401 });
}

/**
 * Shared handler for BFF routes. Public routes never attach the owner key.
 * Owner routes verify the session cookie before proxying.
 */
export async function proxyRequest(
  request: Request,
  path: string,
  options: {
    owner?: boolean;
    ownerKeyOnly?: boolean;
    method?: "GET" | "POST";
    forwardClientIp?: boolean;
  } = {},
): Promise<NextResponse> {
  const method = options.method ?? request.method.toUpperCase();
  if (options.owner) {
    const role = await getSessionRole();
    if (!role) {
      return unauthorized();
    }
    if (options.ownerKeyOnly && role !== "owner") {
      return NextResponse.json(errorEnvelope("owner key session required"), { status: 403 });
    }
  }
  const headers: Record<string, string> = {};
  if (options.forwardClientIp) {
    const forwarded = request.headers.get("x-forwarded-for");
    if (forwarded) {
      headers["X-Forwarded-For"] = forwarded;
    }
  }
  let body: string | null = null;
  if (method !== "GET" && method !== "HEAD") {
    body = await request.text();
    if (!body) {
      body = null;
    }
  }
  const result = await callBackend(path, {
    method: method === "GET" ? "GET" : "POST",
    body,
    headers,
    owner: options.owner,
  });
  return toResponse(result);
}

export function internalError(message = "unexpected server error"): NextResponse {
  return NextResponse.json(errorEnvelope(message), { status: 500 });
}
