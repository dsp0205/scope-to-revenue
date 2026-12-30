import { NextResponse } from "next/server";

import { createSessionToken, SESSION_COOKIE, sessionCookieOptions } from "@/lib/auth";
import { callBackend } from "@/lib/backend";
import { clientKey, createRateLimiter } from "@/lib/rateLimit";

export const maxDuration = 60;

const isRateLimited = createRateLimiter({ windowMs: 5 * 60 * 1000, maxAttempts: 10 });

export async function POST(request: Request): Promise<NextResponse> {
  if (isRateLimited(clientKey(request))) {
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
