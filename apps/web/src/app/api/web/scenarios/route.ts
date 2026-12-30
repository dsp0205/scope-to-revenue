import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

export async function GET(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/scenarios", { method: "GET" });
}
