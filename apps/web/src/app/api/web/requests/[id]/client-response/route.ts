import { proxyRequest } from "@/lib/backend";

export const maxDuration = 60;

const UUID_RE = /^[0-9a-fA-F-]{36}$/;

export async function POST(
  request: Request,
  context: { params: Promise<{ id: string }> },
): Promise<Response> {
  const { id } = await context.params;
  if (!UUID_RE.test(id)) {
    return Response.json(
      { success: false, data: null, error: "scope request not found" },
      { status: 404 },
    );
  }
  return proxyRequest(request, `/api/requests/${id}/client-response`, {
    owner: true,
    method: "POST",
  });
}
