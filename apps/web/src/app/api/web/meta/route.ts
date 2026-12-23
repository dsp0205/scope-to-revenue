import { proxyRequest } from "@/lib/backend";

export async function GET(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/meta", { owner: true, method: "GET" });
}
