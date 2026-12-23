import { proxyRequest } from "@/lib/backend";

export async function POST(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/admin/reset-demo", { owner: true, method: "POST" });
}
