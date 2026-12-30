import { NextResponse } from "next/server";

import { createSessionToken, SESSION_COOKIE, sessionCookieOptions } from "@/lib/auth";
import { callBackend } from "@/lib/backend";

export const maxDuration = 60;

const WINDOW_MS = 5 * 60 * 1000;
const MAX_ATTEMPTS = 10;
const attempts = new Map<string, number[]>();

function clientKey(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded?.trim()) {
    return forwarded.split(",")[0].trim();
  }
  return "local";
}

function isRateLimited(key: string): boolean {
  const now = Date.now();
  const recent = (attempts.get(key) ?? []).filter((ts) => now - ts < WINDOW_MS);
  if (recent.length >= MAX_ATTEMPTS) {
    attempts.set(key, recent);
    return true;
  }
  recent.push(now);
  attempts.set(key, recent);
  if (attempts.size > 5000) {
    attempts.clear();
  }
  return false;
}

export async function POST(request: Request): Promise<NextResponse> {
  const key = clientKey(request);
  if (isRateLimited(key)) {
    return NextResponse.json(
      { success: false, data: null, error: "Too many sign-in attempts. Try again in a few minutes." },
      { status: 429, headers: { "Retry-After": "300" } },
    );
  }
  let accessKey = "";
  try {
    const body = (await request.json()) as { accessKey?: unknown };
    accessKey = typeof body.accessKey === "string" ? body.accessKey.trim() : "";
  } catch {
    return NextResponse.json(
      { success: false, data: null, error: "Invalid request body." },
      { status: 400 },
    );
  }
  if (!accessKey || accessKey.length > 512) {
    return NextResponse.json(
      { success: false, data: null, error: "Enter the owner access key." },
      { status: 400 },
    );
  }

  // Verify the key against the backend before creating a browser session.
  const verified = await callBackend("/api/meta", { owner: true, accessKey });
  if (verified.status !== 200) {
    const message =
      verified.status === 401
        ? "That access key was not accepted."
        : verified.status === 502
          ? "The backend is unavailable. Start the API server and try again."
          : (verified.payload as { error?: string })?.error ?? "Sign-in failed.";
    const status = verified.status === 401 || verified.status === 502 ? verified.status : 503;
    return NextResponse.json({ success: false, data: null, error: message }, { status });
  }

  const response = NextResponse.json({ success: true, data: { owner: true }, error: null });
  response.cookies.set(SESSION_COOKIE, createSessionToken(), sessionCookieOptions());
  return response;
}
