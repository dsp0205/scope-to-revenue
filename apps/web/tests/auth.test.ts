import { describe, expect, it } from "vitest";

import {
  createSessionToken,
  parseSessionToken,
  signSession,
  verifySessionToken,
} from "@/lib/auth";

const NOW = 1_800_000_000;
const SECRET = "test-session-secret";

describe("owner session tokens", () => {
  it("creates and verifies a signed session token", () => {
    const token = createSessionToken(NOW);
    expect(token.startsWith("owner.")).toBe(true);
    expect(verifySessionToken(token, NOW + 10)).toBe(true);
  });

  it("rejects tampered, malformed, expired, and future tokens", () => {
    const token = createSessionToken(NOW);
    const [prefix, exp, sig] = token.split(".");
    expect(verifySessionToken(`${prefix}.${exp}.${sig}x`, NOW)).toBe(false);
    expect(verifySessionToken("not-a-token", NOW)).toBe(false);
    expect(verifySessionToken(undefined, NOW)).toBe(false);
    expect(verifySessionToken("", NOW)).toBe(false);
    // Expired beyond the 7-day TTL.
    expect(verifySessionToken(token, NOW + 7 * 24 * 3600 + 10)).toBe(false);
    // Token with a too-far-future expiry (replayed/injected).
    const farExp = NOW + 30 * 24 * 3600;
    expect(verifySessionToken(`owner.${farExp}.${signSession(farExp)}`, NOW)).toBe(false);
  });

  it("rejects tokens signed with a different secret", () => {
    const token = createSessionToken(NOW);
    expect(verifySessionToken(token, NOW, "some-other-secret")).toBe(false);
  });

  it("creates a demo-reader token that is valid but not a key-owner session", () => {
    const token = createSessionToken(NOW, "demo");
    expect(token.startsWith("demo.")).toBe(true);
    expect(verifySessionToken(token, NOW + 10)).toBe(true);
    expect(parseSessionToken(token, NOW + 10)).toBe("demo");
    expect(parseSessionToken(createSessionToken(NOW), NOW + 10)).toBe("owner");
  });

  it("rejects a demo token whose role prefix is rewritten to owner", () => {
    const demo = createSessionToken(NOW, "demo");
    const forged = demo.replace(/^demo\./, "owner.");
    expect(parseSessionToken(forged, NOW)).toBeNull();
    expect(verifySessionToken(forged, NOW)).toBe(false);
  });
});
