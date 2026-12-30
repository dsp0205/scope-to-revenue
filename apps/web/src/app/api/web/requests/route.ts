import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

const ALLOWED_STATUSES = new Set([
  "pending_analysis",
  "pending_decision",
  "draft_staged",
  "awaiting_client",
  "client_approved",
  "client_declined",
  "closed",
]);

export async function GET(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const params = new URLSearchParams();
  const status = url.searchParams.get("status");
  if (status && ALLOWED_STATUSES.has(status)) {
    params.set("status", status);
  }
  const limit = url.searchParams.get("limit");
  if (limit && /^\d{1,3}$/.test(limit)) {
    params.set("limit", limit);
  }
  if (url.searchParams.get("demo_only") === "true") {
    params.set("demo_only", "true");
  }
  const query = params.toString();
  return proxyRequest(request, `/api/requests${query ? `?${query}` : ""}`, {
    owner: true,
    method: "GET",
  });
}
