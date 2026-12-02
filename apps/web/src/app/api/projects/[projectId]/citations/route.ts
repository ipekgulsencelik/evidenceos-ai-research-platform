import { NextRequest, NextResponse } from "next/server";
import { callBackend, gatewayResponseHeaders } from "@/lib/server-proxy";
import { isUuid } from "@/lib/workspace";
import { normalizeSavedDoi, parseSavedCitationRequest, isSavedCitation, isSavedCitationList } from "@/lib/saved-citations";

interface Context { params: Promise<{ projectId: string }> }
function invalid(detail: string, status = 422) {
  return NextResponse.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}
function target(projectId: string) {
  return "/api/v1/projects/" + projectId + "/citations";
}

export async function GET(_request: NextRequest, context: Context): Promise<NextResponse> {
  const { projectId } = await context.params;
  if (!isUuid(projectId)) return invalid("Invalid project ID.");
  const result = await callBackend(target(projectId) + "?limit=100", undefined, { timeout: "standard" });
  if (result.status === 200 && !isSavedCitationList(result.body, projectId)) return invalid("Unexpected citation list.", 502);
  return NextResponse.json(result.body, { status: result.status, headers: gatewayResponseHeaders(result) });
}

export async function POST(request: NextRequest, context: Context): Promise<NextResponse> {
  const { projectId } = await context.params;
  if (!isUuid(projectId)) return invalid("Invalid project ID.");
  const body = parseSavedCitationRequest(await request.json().catch(() => null));
  if (!body) return invalid("A valid DOI and explicit expected title are required.");
  const result = await callBackend(target(projectId), {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }, { timeout: "standard" });
  if (result.status === 200 && (!isSavedCitation(result.body, projectId) || result.body.doi !== body.doi)) {
    return invalid("Unexpected citation response.", 502);
  }
  return NextResponse.json(result.body, { status: result.status, headers: gatewayResponseHeaders(result) });
}

export async function DELETE(request: NextRequest, context: Context): Promise<NextResponse> {
  const { projectId } = await context.params;
  const doi = normalizeSavedDoi(request.nextUrl.searchParams.get("doi"));
  if (!isUuid(projectId) || !doi) return invalid("Invalid project ID or DOI.");
  const result = await callBackend(target(projectId) + "?" + new URLSearchParams({ doi }), { method: "DELETE" }, { timeout: "standard" });
  if (result.status === 204) return new NextResponse(null, { status: 204, headers: gatewayResponseHeaders(result) });
  return NextResponse.json(result.body, { status: result.status, headers: gatewayResponseHeaders(result) });
}
