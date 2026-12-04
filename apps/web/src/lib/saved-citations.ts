import type { CitationAuthor } from "./academic";
import { isUuid } from "./workspace";

export interface SavedCitation {
  project_id: string;
  doi: string;
  title: string;
  publication_year: number | null;
  authors: CitationAuthor[];
  verified_at: string;
  revision?: number;
  publication_type?: string | null;
  journal?: string | null;
  volume?: string | null;
  issue?: string | null;
  pages?: string | null;
  article_number?: string | null;
}

export function normalizeSavedDoi(value: unknown): string | null {
  if (typeof value !== "string" || value.length > 300) return null;
  const doi = value.trim().replace(/^doi:\s*/i, "").replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").toLowerCase();
  return doi.length <= 255 && /^10\.\d{4,9}\/[!-~]+$/.test(doi) ? doi : null;
}

export function parseSavedCitationRequest(value: unknown): { doi: string; expected_title: string } | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  if (Object.keys(body).length !== 2 || typeof body.expected_title !== "string") return null;
  const doi = normalizeSavedDoi(body.doi), title = body.expected_title.trim();
  return doi && title.length > 0 && title.length <= 500 ? { doi, expected_title: title } : null;
}

function isAuthor(value: unknown): value is CitationAuthor {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const a = value as Record<string, unknown>;
  if (!["given_name", "family_name", "literal_name", "orcid"].every(k =>
    a[k] === null || (typeof a[k] === "string" && (a[k] as string).length <= 500))) return false;
  return typeof a.literal_name === "string" && !!a.literal_name.trim()
    ? !a.given_name && !a.family_name
    : typeof a.family_name === "string" && !!a.family_name.trim();
}

function validOptionalText(value: unknown, maximum: number): boolean {
  return value === undefined || value === null ||
    (typeof value === "string" && value.trim().length > 0 && value.length <= maximum &&
      !/[\x00-\x1f]/.test(value));
}

export function isSavedCitation(value: unknown, projectId: string): value is SavedCitation {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const c = value as Partial<SavedCitation>;
  return typeof c.project_id === "string" && isUuid(c.project_id) && c.project_id === projectId
    && typeof c.doi === "string" && normalizeSavedDoi(c.doi) === c.doi
    && typeof c.title === "string" && c.title.trim().length > 0 && c.title.length <= 500
    && (c.publication_year === null || (typeof c.publication_year === "number"
      && Number.isInteger(c.publication_year) && c.publication_year >= 1 && c.publication_year <= 9999))
    && Array.isArray(c.authors) && c.authors.length > 0 && c.authors.length <= 1000 && c.authors.every(isAuthor)
    && validOptionalText(c.publication_type, 80)
    && validOptionalText(c.journal, 500)
    && validOptionalText(c.volume, 80)
    && validOptionalText(c.issue, 80)
    && validOptionalText(c.pages, 160)
    && validOptionalText(c.article_number, 80)
    && (c.revision === undefined || validRevision(c.revision))
    && typeof c.verified_at === "string" && Number.isFinite(Date.parse(c.verified_at));
}

export function isSavedCitationList(value: unknown, projectId: string): value is SavedCitation[] {
  return Array.isArray(value) && value.length <= 100 && value.every(c => isSavedCitation(c, projectId))
    && new Set(value.map(c => c.doi)).size === value.length;
}

export function filterSavedCitations(entries: readonly SavedCitation[], query: string): SavedCitation[] {
  const needle = query.trim().toLowerCase();
  return entries.filter(c => [c.title, c.doi, ...c.authors.map(a =>
    a.literal_name ?? [a.given_name, a.family_name].filter(Boolean).join(" "))].some(s => s.toLowerCase().includes(needle)));
}


export function validRevision(value: unknown): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 20;
}

export function validRevisionTimestamp(value: unknown): value is string {
  return typeof value === "string" && value.length <= 40 &&
    /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value) &&
    Number.isFinite(Date.parse(value));
}

export type VersionedCitation = SavedCitation & { revision: number };
export function isVersionedCitation(value: unknown, projectId: string): value is VersionedCitation {
  return isSavedCitation(value, projectId) && validRevision(value.revision) &&
    validRevisionTimestamp(value.verified_at);
}

export interface RefreshCitationRequest {
  doi: string;
  expected_title: string;
  expected_revision: number;
  expected_verified_at: string;
}

export function parseRefreshCitationRequest(value: unknown): RefreshCitationRequest | null {
  if (!value || typeof value !== "object" || Array.isArray(value)) return null;
  const body = value as Record<string, unknown>;
  if (Object.keys(body).length !== 4) return null;
  const identity = parseSavedCitationRequest({ doi: body.doi, expected_title: body.expected_title });
  if (!identity || !validRevision(body.expected_revision) || !validRevisionTimestamp(body.expected_verified_at)) return null;
  // Preserve source microseconds exactly; Date would truncate to milliseconds.
  return { ...identity, expected_revision: body.expected_revision, expected_verified_at: body.expected_verified_at };
}

export function isRefreshResponse(value: unknown, projectId: string, request: RefreshCitationRequest): value is VersionedCitation {
  return isVersionedCitation(value, projectId) && value.doi === request.doi &&
    ((value.revision === request.expected_revision && value.verified_at === request.expected_verified_at) ||
      (value.revision === request.expected_revision + 1 && value.verified_at !== request.expected_verified_at));
}

export function isCitationHistory(value: unknown, projectId: string, doi: string): value is VersionedCitation[] {
  return Array.isArray(value) && value.length <= 19 && value.every((entry, index) =>
    isVersionedCitation(entry, projectId) && entry.doi === doi &&
    entry.revision === value.length - index);
}
