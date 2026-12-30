// Session gate. The backend owner key never leaves the server: it lives in
// env, is used only inside server routes, and the browser only receives an
// HttpOnly signed session cookie.
//
// Two signed roles exist:
// - "owner": entered with OWNER_ACCESS_KEY; can reset/administer the demo.
// - "demo": public visitor access to the shared demo workspace, created by
//   the one-click demo entry route when PUBLIC_DEMO_ACCESS is enabled.

import { createHmac, timingSafeEqual } from "node:crypto";
import { cookies } from "next/headers";

export const SESSION_COOKIE = "str_owner_session";
export const SESSION_TTL_SECONDS = 7 * 24 * 60 * 60;

export type SessionRole = "owner" | "demo";
const SESSION_ROLES: ReadonlySet<string> = new Set<SessionRole>(["owner", "demo"]);

function sessionSecret(): string {
  const configured = process.env.SESSION_SECRET?.trim();
  if (configured) {
    return configured;
  }
  // Local-dev fallback so the demo works with only OWNER_ACCESS_KEY set.
  const ownerKey = process.env.OWNER_ACCESS_KEY?.trim() || "dev-owner-key";
  return `dev-only-session-secret:${ownerKey}`;
}

function signPayload(role: SessionRole, expEpochSeconds: number, secret: string): string {
  return createHmac("sha256", secret).update(`${role}.${expEpochSeconds}`).digest("base64url");
}

export function signSession(expEpochSeconds: number, secret = sessionSecret()): string {
  return signPayload("owner", expEpochSeconds, secret);
}

export function createSessionToken(
  nowEpochSeconds = Math.floor(Date.now() / 1000),
  role: SessionRole = "owner",
): string {
  const exp = nowEpochSeconds + SESSION_TTL_SECONDS;
  return `${role}.${exp}.${signPayload(role, exp, sessionSecret())}`;
}

export function parseSessionToken(
  token: string | undefined | null,
  nowEpochSeconds = Math.floor(Date.now() / 1000),
  secret = sessionSecret(),
): SessionRole | null {
  if (!token) {
    return null;
  }
  const parts = token.split(".");
  if (parts.length !== 3 || !SESSION_ROLES.has(parts[0])) {
    return null;
  }
  const role = parts[0] as SessionRole;
  const exp = Number(parts[1]);
  if (!Number.isInteger(exp) || exp <= nowEpochSeconds || exp - nowEpochSeconds > SESSION_TTL_SECONDS + 60) {
    return null;
  }
  const expected = signPayload(role, exp, secret);
  const provided = parts[2];
  const expectedBuffer = Buffer.from(expected);
  const providedBuffer = Buffer.from(provided);
  if (expectedBuffer.length !== providedBuffer.length) {
    return null;
  }
  return timingSafeEqual(expectedBuffer, providedBuffer) ? role : null;
}

export function verifySessionToken(
  token: string | undefined | null,
  nowEpochSeconds = Math.floor(Date.now() / 1000),
  secret = sessionSecret(),
): boolean {
  return parseSessionToken(token, nowEpochSeconds, secret) !== null;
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

export async function getSessionRole(): Promise<SessionRole | null> {
  const store = await cookies();
  return parseSessionToken(store.get(SESSION_COOKIE)?.value);
}

export async function isOwnerAuthenticated(): Promise<boolean> {
  return (await getSessionRole()) !== null;
}

export function publicDemoAccessEnabled(): boolean {
  return process.env.PUBLIC_DEMO_ACCESS?.trim().toLowerCase() !== "false";
}

export function ownerAccessKey(): string {
  return process.env.OWNER_ACCESS_KEY?.trim() || "dev-owner-key";
}

export function backendUrl(): string {
  return (process.env.BACKEND_URL?.trim() || "http://127.0.0.1:8000").replace(/\/$/, "");
}
