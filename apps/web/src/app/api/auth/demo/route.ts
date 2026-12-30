import { NextResponse } from "next/server";

import {
  createSessionToken,
  publicDemoAccessEnabled,
  SESSION_COOKIE,
  sessionCookieOptions,
} from "@/lib/auth";
import { clientKey, createRateLimiter } from "@/lib/rateLimit";

const isRateLimited = createRateLimiter({ windowMs: 5 * 60 * 1000, maxAttempts: 60 });

// Visitor entry to the shared owner demo. No access key is exposed: the
// browser gets a signed HttpOnly "demo" session cookie and the server still
// holds the backend owner key.
export async function POST(request: Request): Promise<NextResponse> {
  if (!publicDemoAccessEnabled()) {
    return NextResponse.json(
      { success: false, data: null, error: "Public demo access is disabled." },
      { status: 403 },
    );
  }
  if (isRateLimited(clientKey(request))) {
    return NextResponse.json(
      { success: false, data: null, error: "Too many demo entries. Try again in a few minutes." },
      { status: 429, headers: { "Retry-After": "300" } },
    );
  }
  const response = NextResponse.json({ success: true, data: { role: "demo" }, error: null });
  response.cookies.set(SESSION_COOKIE, createSessionToken(undefined, "demo"), sessionCookieOptions());
  return response;
}
