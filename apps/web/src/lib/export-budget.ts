/** Local export work budget, distinct from the final 4 MiB artifact limit.
 * Count UTF-16 code units without encoding or copying large input strings.
 * Reject rather than truncate bibliographic fields or silently drop references.
 */
import type { CitationEntry } from "./citation-collection";
import type { CitationSpan, JournalCitationStyle } from "./journal-citation";
import type { SavedCitation } from "./saved-citations";

export const EXPORT_INPUT_LIMIT = 256 * 1024;
const ERROR = "Reference export exceeds the input work limit (256 Ki UTF-16 code units). Select fewer references.";
const MAX_FRAGMENTS = 64;

class ExportBudget {
  private remaining = EXPORT_INPUT_LIMIT;

  consume(...values: readonly (string | null | undefined)[]) {
    for (const value of values) {
      this.remaining -= value?.length ?? 0;
      if (this.remaining < 0) throw new Error(ERROR);
    }
  }
}

export function assertSavedExportBudget(entries: readonly SavedCitation[]): void {
  const budget = new ExportBudget();
  for (const entry of entries) {
    budget.consume(entry.doi, entry.title, entry.publication_type, entry.journal, entry.volume,
      entry.issue, entry.pages, entry.article_number, entry.verified_at);
    for (const author of entry.authors) {
      budget.consume(author.given_name, author.family_name, author.literal_name, author.orcid);
    }
  }
}

function consumeFragments(budget: ExportBudget, spans: readonly CitationSpan[], warnings: readonly string[]) {
  // Even empty spans produce XML markup; bound the object count independently.
  if (spans.length > MAX_FRAGMENTS || warnings.length > MAX_FRAGMENTS) {
    throw new Error("Reference export exceeds the formatting fragment limit.");
  }
  for (const span of spans) budget.consume(span.text);
  for (const warning of warnings) budget.consume(warning);
}

export function assertDraftRenderBudget(
  entries: readonly CitationEntry[], style: JournalCitationStyle,
): void {
  if (style !== "apa7" && style !== "vancouver") throw new Error("Unsupported citation style.");
  const budget = new ExportBudget();
  for (const entry of entries) {
    budget.consume(entry.doi, entry.title, entry.authorKey, entry[style]);
    consumeFragments(budget, entry.spans[style], entry.warnings[style]);
  }
}

export function assertSingleDraftRenderBudget(spans: readonly CitationSpan[], warnings: readonly string[], text: string): void {
  const budget = new ExportBudget();
  budget.consume(text);
  consumeFragments(budget, spans, warnings);
}
