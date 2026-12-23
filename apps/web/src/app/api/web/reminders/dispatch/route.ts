import { proxyRequest } from "@/lib/backend";

export async function POST(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/reminders/dispatch", { owner: true, method: "POST" });
}
