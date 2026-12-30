import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

export async function POST(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/playground/run", {
    method: "POST",
    forwardClientIp: true,
  });
}
