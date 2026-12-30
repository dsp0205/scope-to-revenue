// In-memory per-instance rate limiting for auth routes. Good enough to stop
// casual abuse of the public demo; Vercel edge/WAF handles real traffic.

export function clientKey(request: Request): string {
  const forwarded = request.headers.get("x-forwarded-for");
  if (forwarded?.trim()) {
    return forwarded.split(",")[0].trim();
  }
  return "local";
}

export function createRateLimiter(options: {
  windowMs: number;
  maxAttempts: number;
  maxKeys?: number;
}): (key: string) => boolean {
  const { windowMs, maxAttempts, maxKeys = 5000 } = options;
  const attempts = new Map<string, number[]>();

  return function isRateLimited(key: string): boolean {
    const now = Date.now();
    const recent = (attempts.get(key) ?? []).filter((ts) => now - ts < windowMs);
    if (recent.length >= maxAttempts) {
      attempts.set(key, recent);
      return true;
    }
    recent.push(now);
    attempts.set(key, recent);
    if (attempts.size > maxKeys) {
      attempts.clear();
    }
    return false;
  };
}
