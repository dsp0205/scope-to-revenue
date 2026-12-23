import { proxyRequest } from "@/lib/backend";

export async function POST(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/playground/run", {
    method: "POST",
    forwardClientIp: true,
  });
}
