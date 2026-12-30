import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

export async function POST(request: Request): Promise<Response> {
  return proxyRequest(request, "/api/reminders/dispatch", { owner: true, method: "POST" });
}
