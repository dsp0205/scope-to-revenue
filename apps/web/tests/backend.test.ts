import { afterEach, describe, expect, it, vi } from "vitest";

import { callBackend, toResponse } from "@/lib/backend";

afterEach(() => {
  vi.unstubAllGlobals();
  delete process.env.BACKEND_URL;
  delete process.env.OWNER_ACCESS_KEY;
});

describe("backend server proxy helpers", () => {
  it("attaches the owner key server-side for owner calls", async () => {
    process.env.BACKEND_URL = "http://backend.test";
    process.env.OWNER_ACCESS_KEY = "secret-owner-key";
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ success: true, data: { ok: true }, error: null }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    const result = await callBackend("/api/meta", { owner: true });
    expect(result.status).toBe(200);
    expect(result.payload).toEqual({ success: true, data: { ok: true }, error: null });
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("http://backend.test/api/meta");
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer secret-owner-key");
    expect(init.cache).toBe("no-store");
  });

  it("never attaches authorization for public calls", async () => {
    process.env.OWNER_ACCESS_KEY = "secret-owner-key";
    const fetchMock = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ success: true, data: [], error: null }), { status: 200 }),
    );
    vi.stubGlobal("fetch", fetchMock);
    await callBackend("/api/scenarios");
    const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("returns a structured 502 when the backend is unreachable", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("fetch failed")));
    const result = await callBackend("/api/health");
    expect(result.status).toBe(502);
    expect((result.payload as { success: boolean }).success).toBe(false);
    expect((result.payload as { error: string }).error).toContain("unavailable");
  });

  it("converts non-JSON backend responses into an error envelope", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>oops</html>", { status: 500 })));
    const result = await callBackend("/api/health");
    expect(result.status).toBe(500);
    expect((result.payload as { error: string }).error).toContain("non-JSON");
  });

  it("forwards Retry-After on rate limit responses", async () => {
    const result = toResponse({
      status: 429,
      payload: { success: false, data: null, error: "slow down" },
      retryAfter: "42",
    });
    expect(result.status).toBe(429);
    expect(result.headers.get("Retry-After")).toBe("42");
    expect(result.headers.get("Cache-Control")).toBe("no-store");
  });
});
