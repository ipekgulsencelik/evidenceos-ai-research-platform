import { NextRequest, NextResponse } from "next/server";
import { callBackend, gatewayResponseHeaders } from "@/lib/server-proxy";
import { isUuid } from "@/lib/workspace";
import { normalizeSavedDoi, isCitationHistory } from "@/lib/saved-citations";

interface Context { params: Promise<{ projectId: string }> }
function invalid(detail: string, status = 422) {
  return NextResponse.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}
export async function GET(request: NextRequest, context: Context): Promise<NextResponse> {
  const { projectId } = await context.params;
  const doi = normalizeSavedDoi(request.nextUrl.searchParams.get("doi"));
  if (!isUuid(projectId) || !doi) return invalid("Invalid project ID or DOI.");
  const result = await callBackend("/api/v1/projects/" + projectId + "/citations/history?" +
    new URLSearchParams({ doi }), undefined, { timeout: "standard" });
  if (result.status === 200 && !isCitationHistory(result.body, projectId, doi)) {
    return invalid("Unexpected citation history.", 502);
  }
  return NextResponse.json(result.body, { status: result.status, headers: gatewayResponseHeaders(result) });
}
