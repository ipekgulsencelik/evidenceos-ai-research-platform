import { NextRequest, NextResponse } from "next/server";
import { callBackend, gatewayResponseHeaders } from "@/lib/server-proxy";
import { isUuid } from "@/lib/workspace";
import { parseRefreshCitationRequest, isRefreshResponse } from "@/lib/saved-citations";

interface Context { params: Promise<{ projectId: string }> }
function invalid(detail: string, status = 422) {
  return NextResponse.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}
export async function POST(request: NextRequest, context: Context): Promise<NextResponse> {
  const { projectId } = await context.params;
  if (!isUuid(projectId)) return invalid("Invalid project ID.");
  const body = parseRefreshCitationRequest(await request.json().catch(() => null));
  if (!body) return invalid("A valid identity and exact revision precondition are required.");
  const result = await callBackend("/api/v1/projects/" + projectId + "/citations/refresh", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }, { timeout: "standard" });
  if (result.status === 200 && !isRefreshResponse(result.body, projectId, body)) {
    return invalid("Unexpected citation refresh response.", 502);
  }
  return NextResponse.json(result.body, { status: result.status, headers: gatewayResponseHeaders(result) });
}
