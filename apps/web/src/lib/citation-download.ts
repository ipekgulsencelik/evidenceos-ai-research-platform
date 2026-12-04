/** Pure artifact contracts; no DOM, provider requests or filesystem access. */
import { assertSingleDraftRenderBudget } from "./export-budget";
import { renderCitationCollection, type CitationEntry } from "./citation-collection";
import type { BibliographyFormat } from "./bibliography";
import type { JournalCitationPreview, JournalCitationStyle } from "./journal-citation";

export interface TextDownloadArtifact {
  readonly filename: string;
  readonly text: string;
  readonly mimeType: "text/plain;charset=utf-8" | "text/html;charset=utf-8";
}
const MAX_BYTES = 4 * 1024 * 1024;
export function boundedTextArtifact(filename: string, text: string, mimeType: TextDownloadArtifact["mimeType"] = "text/plain;charset=utf-8"): TextDownloadArtifact {
  if (!text.trim()) throw new Error("No usable reference text.");
  if (text.length > MAX_BYTES || new TextEncoder().encode(text).length > MAX_BYTES) {
    throw new Error("Reference export exceeds the 4 MiB limit.");
  }
  return { filename, text, mimeType };
}
export function bibliographyArtifact(output: string, format: BibliographyFormat): TextDownloadArtifact {
  if (format !== "bibtex" && format !== "ris") throw new Error("Unsupported bibliography format.");
  return boundedTextArtifact(format === "bibtex" ? "evidenceos-references.bib" : "evidenceos-references.ris", output);
}
export function journalDraftArtifact(preview: JournalCitationPreview, style: JournalCitationStyle): TextDownloadArtifact {
  if (!preview.ok) throw new Error("A usable citation draft is required.");
  if (style !== "apa7" && style !== "vancouver") throw new Error("Unsupported citation style.");
  assertSingleDraftRenderBudget(preview.spans, preview.warnings, preview.text);
  // Keep the citation itself copyable. Review warnings travel with the file.
  const text = "REFERENCE DRAFT — MANUAL REVIEW REQUIRED\n\n" + preview.text +
    "\n\nReview notes:\n" + preview.warnings.map(warning => "- " + warning).join("\n") + "\n";
  return boundedTextArtifact("evidenceos-" + style + "-citation-draft.txt", text);
}

export function collectionArtifact(entries: readonly CitationEntry[], style: JournalCitationStyle): TextDownloadArtifact {
  return boundedTextArtifact("evidenceos-" + style + "-reference-list-draft.txt", renderCitationCollection(entries, style));
}
