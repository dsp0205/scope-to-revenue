// Owner session gate. The backend owner key never leaves the server:
// it lives in env, is used only inside server routes, and the browser only
// receives an HttpOnly signed session cookie after a successful login.

import { createHmac, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";

export const SESSION_COOKIE = "str_owner_session";
export const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;

function sessionSecret(): string {
  const configured = process.env.SESSION_SECRET?.trim();
  if (configured) {
    return configured;
  }
  // Local-dev fallback so the demo works with only OWNER_ACCESS_KEY set.
  const ownerKey = process.env.OWNER_ACCESS_KEY?.trim() || "dev-owner-key";
  return `dev-only-session-secret:${ownerKey}`;
}

export function signSession(expEpochSeconds: number, secret = sessionSecret()): string {
  return createHmac("sha256", secret).update(`owner.${expEpochSeconds}`).digest("base64url");
}

export function createSessionToken(nowEpochSeconds = Math.floor(Date.now() / 1000)): string {
  const exp = nowEpochSeconds + SESSION_TTL_SECONDS;
  return `owner.${exp}.${signSession(exp)}`;
}

export function verifySessionToken(
  token: string | undefined | null,
  nowEpochSeconds = Math.floor(Date.now() / 1000),
  secret = sessionSecret(),
): boolean {
  if (!token) {
    return false;
  }
  const parts = token.split(".");
  if (parts.length !== 3 || parts[0] !== "owner") {
    return false;
  }
  const exp = Number(parts[1]);
  if (!Number.isInteger(exp) || exp <= nowEpochSeconds || exp - nowEpochSeconds > SESSION_TTL_SECONDS + 60) {
    return false;
  }
  const expected = signSession(exp, secret);
  const provided = parts[2];
  const expectedBuffer = Buffer.from(expected);
  const providedBuffer = Buffer.from(provided);
  if (expectedBuffer.length !== providedBuffer.length) {
    return false;
  }
  return timingSafeEqual(expectedBuffer, providedBuffer);
}

export function sessionCookieOptions() {
  return {
    httpOnly: true,
    sameSite: "lax" as const,
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: SESSION_TTL_SECONDS,
  };
}

export async function isOwnerAuthenticated(): Promise<boolean> {
  const store = await cookies();
  return verifySessionToken(store.get(SESSION_COOKIE)?.value);
}

export function ownerAccessKey(): string {
  return process.env.OWNER_ACCESS_KEY?.trim() || "dev-owner-key";
}

export function backendUrl(): string {
  return (process.env.BACKEND_URL?.trim() || "http://127.0.0.1:8000").replace(/\/$/, "");
}
