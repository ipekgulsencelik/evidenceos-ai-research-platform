/** Local, bounded collection of source-matched journal drafts. */
import { assertDraftRenderBudget } from "./export-budget";
import type { AcademicWork, CitationCheck } from "./academic";
import { previewJournalCitation, type JournalCitationStyle, type CitationSpan } from "./journal-citation";

export const COLLECTION_LIMIT = 25;
export interface CitationEntry {
  readonly doi: string;
  readonly title: string;
  readonly authorKey: string;
  readonly year: number;
  readonly apa7: string;
  readonly vancouver: string;
  readonly spans: Readonly<Record<JournalCitationStyle, readonly CitationSpan[]>>;
  readonly warnings: Readonly<Record<JournalCitationStyle, readonly string[]>>;
}
export type CollectionUpdate =
  | { ok: true; entries: readonly CitationEntry[] }
  | { ok: false; reason: string };

export function addCitation(entries: readonly CitationEntry[], work: AcademicWork, check: CitationCheck): CollectionUpdate {
  const apa = previewJournalCitation(work, check, "apa7");
  if (!apa.ok) return { ok: false, reason: apa.reason };
  const vancouver = previewJournalCitation(work, check, "vancouver");
  if (!vancouver.ok) return { ok: false, reason: vancouver.reason };
  const doi = check.doi.trim().replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "").toLowerCase();
  if (entries.some(entry => entry.doi === doi)) return { ok: false, reason: "This DOI is already in the collection." };
  if (entries.length >= COLLECTION_LIMIT) return { ok: false, reason: "The collection is limited to 25 references." };
  // Both preview strategies require a structured byline and usable year.
  const authors = check.crossref_authors;
  if (!authors?.length || work.publication_year === null) return { ok: false, reason: "Missing author or year metadata." };
  const authorKey = authors.map(a => (a.literal_name || a.family_name || "").trim() + " " + (a.given_name || "").trim()).join("\u001f");
  return { ok: true, entries: [...entries, {
    doi, title: work.title, authorKey, year: work.publication_year,
    apa7: apa.text, vancouver: vancouver.text, spans: { apa7: apa.spans, vancouver: vancouver.spans }, warnings: { apa7: apa.warnings, vancouver: vancouver.warnings },
  }] };
}

export function removeCitation(entries: readonly CitationEntry[], doi: string): readonly CitationEntry[] {
  return entries.filter(entry => entry.doi !== doi);
}
const collator = new Intl.Collator("en", { sensitivity: "base" });
export function orderCitations(entries: readonly CitationEntry[], style: JournalCitationStyle): readonly CitationEntry[] {
  if (style === "vancouver") return [...entries];
  if (style !== "apa7") throw new Error("Unsupported citation style.");
  return [...entries].sort((a, b) => collator.compare(a.authorKey, b.authorKey) ||
    a.year - b.year || collator.compare(a.title, b.title) || (a.doi < b.doi ? -1 : a.doi > b.doi ? 1 : 0));
}

export function renderCitationCollection(entries: readonly CitationEntry[], style: JournalCitationStyle): string {
  if (!entries.length || entries.length > COLLECTION_LIMIT || new Set(entries.map(e => e.doi)).size !== entries.length) {
    throw new Error("A collection of 1–25 unique references is required.");
  }
  assertDraftRenderBudget(entries, style);
  const ordered = orderCitations(entries, style);
  const lines = ordered.map((entry, i) => (style === "vancouver" ? (i + 1) + ". " : "") + entry[style]);
  const notes = ordered.map(entry => entry.doi + ":\n" + entry.warnings[style].map(w => "- " + w).join("\n"));
  const ordering = style === "apa7"
    ? "Approximate alphabetical order; review author ordering and same-author/year suffixes."
    : "Numbered in collection insertion order; reconcile with first appearance in your manuscript.";
  return "REFERENCE LIST DRAFT — MANUAL REVIEW REQUIRED\n" + ordering + "\n\n" +
    lines.join("\n\n") + "\n\nReview notes:\n" + notes.join("\n\n") + "\n";
}
