/** Server-only outbound API transport. Browser clients never learn the backend URL. */
import type { SavedCitation } from "./saved-citations";
import type { AcademicWork, CitationCheck } from "./academic";
import type { EvidenceReport } from "./evidence";
import type { PdfReview } from "./document";
import type { LiteratureProfile } from "./literature";
import type { ResearchProject, ReviewRevision, SavedLiteratureEntry } from "./workspace";
import type { GapComparison, LibraryItem, LibraryMetadata } from "./research-library";
import type { SemanticGapReport } from "./semantic";
import type { MethodologyReport } from "./methodology";
import type { QualityChecklist, QualityRevision } from "./quality";
import { cookies } from "next/headers";
import { readBoundedBackendJson } from "./bounded-backend-json";

import { browserOidcSettings } from "./oidc-client";
import { SESSION_COOKIE, readSession } from "./oidc-session";
import { refreshAccessToken } from "./oidc-client";
import { getSessionRegistry } from "./session-registry";
import { SessionExpired, activeAccessToken } from "./session-tokens";
import { securityEnabled } from "./security";

type BackendPayload =
  | SavedCitation | SavedCitation[] | AcademicWork[] | CitationCheck | EvidenceReport | PdfReview | LiteratureProfile
  | ResearchProject | ResearchProject[] | ReviewRevision | ReviewRevision[]
  | SavedLiteratureEntry | SavedLiteratureEntry[]
  | LibraryItem[] | LibraryMetadata | GapComparison | SemanticGapReport | MethodologyReport | QualityChecklist | QualityRevision | QualityRevision[];

export interface GatewayResult {
  status: number;
  body: BackendPayload | { detail: string };
  retryAfterSeconds?: number;
}

/** Whitelist only the rate-limit retry hint, never arbitrary upstream headers. */
export function gatewayResponseHeaders(result: GatewayResult): Record<string, string> {
  const headers: Record<string, string> = { "Cache-Control": "no-store" };
  if (
    (result.status === 429 || result.status === 503) &&
    result.retryAfterSeconds !== undefined &&
    Number.isInteger(result.retryAfterSeconds) &&
    result.retryAfterSeconds >= 1 &&
    result.retryAfterSeconds <= 86400
  ) {
    headers["Retry-After"] = String(result.retryAfterSeconds);
  }
  return headers;
}

function verifiedRetryAfter(status: number, value: string | null): number | undefined {
  if ((status !== 429 && status !== 503) || !value || !/^[0-9]{1,5}$/.test(value)) {
    return undefined;
  }
  const seconds = Number(value);
  return seconds >= 1 && seconds <= 86400 ? seconds : undefined;
}

/** Upstream time budgets. Each call site picks one explicitly; nothing is
 * inferred from the URL. `aiAnalysis` covers routes that wait on an AI
 * provider (Groq) and can legitimately take over a minute.
 */
export const BACKEND_TIMEOUT_MS = {
  standard: 30000,
  aiAnalysis: 90000,
} as const;

export type BackendTimeout = keyof typeof BACKEND_TIMEOUT_MS;

export interface BackendCallOptions {
  /** Defaults to `standard`. */
  timeout?: BackendTimeout;
}

function endpoint(path: string): URL {
  // Only literal paths from our route handlers are passed here. Never user-provided URLs.
  return new URL(path, process.env.BACKEND_API_URL || "http://127.0.0.1:8001");
}

export async function callBackend(
  path: string,
  init?: RequestInit,
  options: BackendCallOptions = {},
): Promise<GatewayResult> {
  const timeoutMs = BACKEND_TIMEOUT_MS[options.timeout ?? "standard"];
  const oidc = process.env.EVIDENCEOS_SECURITY_MODE === "oidc";
  const protectedMode = securityEnabled(
    process.env.EVIDENCEOS_APP_ENV, process.env.EVIDENCEOS_SECURITY_MODE,
  );
  let token: string | undefined;
  if (oidc) {
    const settings = browserOidcSettings();
    if (!settings) {
      return { status: 503, body: { detail: "Browser OIDC sign-in is not configured." } };
    }
    const cookieStore = await cookies();
    const session = readSession(cookieStore.get(SESSION_COOKIE)?.value);
    if (!session) {
      return { status: 401, body: { detail: "Authentication required." } };
    }
    try {
      token = await activeAccessToken(session.sid, {
        registry: await getSessionRegistry(),
        refresh: (refreshToken) => refreshAccessToken(settings, refreshToken),
        idleSeconds: settings.lifetimes.idleSeconds,
      });
    } catch (cause) {
      if (cause instanceof SessionExpired) {
        return { status: 401, body: { detail: "Authentication required." } };
      }
      return { status: 503, body: { detail: "Session verification temporarily unavailable." } };
    }
  } else {
    token = process.env.EVIDENCEOS_API_SERVICE_TOKEN;
    if (protectedMode && (!token || token.length < 32)) {
      return { status: 503, body: { detail: "Research service authentication is not configured." } };
    }
  }
  try {
    const upstream = await fetch(endpoint(path), {
      ...init,
      headers: {
        Accept: "application/json", ...(init?.headers || {}),
        "Accept-Encoding": "identity",
        ...(protectedMode ? { Authorization: `Bearer ${token}` } : {}),
      },
      cache: "no-store",
      redirect: "manual",
      signal: AbortSignal.timeout(timeoutMs),
    });
    // HTTP 204 intentionally has no response body. Preserve it for DELETE
    // instead of classifying the valid empty response as an upstream failure.
    if (upstream.status === 204) {
      return { status: 204, body: { detail: "" } };
    }
    const payload: unknown = await readBoundedBackendJson(upstream).catch(() => null);
    if (!payload || typeof payload !== "object") {
      return { status: 502, body: { detail: "Unexpected response from research service." } };
    }
    if (!upstream.ok) {
      const value = "detail" in payload ? (payload as { detail: unknown }).detail : null;
      return {
        status: upstream.status >= 400 && upstream.status < 600 ? upstream.status : 502,
        body: { detail: typeof value === "string" ? value : "Research service returned an error." },
        retryAfterSeconds: verifiedRetryAfter(upstream.status, upstream.headers.get("Retry-After")),
      };
    }
    return { status: upstream.status, body: payload as BackendPayload };
  } catch {
    return { status: 502, body: { detail: "Cannot connect to the research service." } };
  }
}
