import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

export async function GET(request: Request): Promise<Response> {
  const url = new URL(request.url);
  const limit = url.searchParams.get("limit");
  const query = limit && /^\d{1,3}$/.test(limit) ? `?limit=${limit}` : "";
  return proxyRequest(request, `/api/revenue${query}`, { owner: true, method: "GET" });
}
