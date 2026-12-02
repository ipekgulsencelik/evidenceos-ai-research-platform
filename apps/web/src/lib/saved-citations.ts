import type { CitationAuthor } from "./academic";
import { isUuid } from "./workspace";

export interface SavedCitation {
  project_id: string;
  doi: string;
  title: string;
  publication_year: number | null;
  authors: CitationAuthor[];
  verified_at: string;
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
