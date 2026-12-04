/** Pure export orchestration for explicitly selected, project-scoped snapshots. */
import { exportSavedBibliography } from "./bibliography";
import { bibliographyArtifact, collectionArtifact, type TextDownloadArtifact } from "./citation-download";
import { COLLECTION_LIMIT, type CitationEntry } from "./citation-collection";
import { previewSavedJournalCitation, type JournalCitationStyle } from "./journal-citation";
import { richCollectionArtifact } from "./rich-citation";
import { docxCollectionArtifact, type DocxArtifact } from "./docx-citation";
import { isSavedCitationList, type SavedCitation } from "./saved-citations";
import { assertSavedExportBudget } from "./export-budget";

export type SavedExportFormat = "apa7-txt" | "apa7-html" | "vancouver-txt" | "vancouver-html" | "bibtex" | "ris";

function validateSelection(projectId: string, entries: readonly SavedCitation[]): void {
  if (!entries.length || entries.length > COLLECTION_LIMIT || !isSavedCitationList(entries, projectId)) {
    throw new Error("Select 1–25 unique references from this project.");
  }
  assertSavedExportBudget(entries);
}

export function exportSavedCitations(projectId: string, entries: readonly SavedCitation[], format: SavedExportFormat): TextDownloadArtifact {
  validateSelection(projectId, entries);
  if (format === "bibtex" || format === "ris") {
    return bibliographyArtifact(exportSavedBibliography(entries, format), format);
  }
  if (!["apa7-txt", "apa7-html", "vancouver-txt", "vancouver-html"].includes(format)) {
    throw new Error("Unsupported reference format.");
  }
  const style: JournalCitationStyle = format.startsWith("apa7") ? "apa7" : "vancouver";
  const drafts = savedDrafts(entries);
  return format.endsWith("-html") ? richCollectionArtifact(drafts, style) : collectionArtifact(drafts, style);
}

function savedDrafts(entries: readonly SavedCitation[]): CitationEntry[] {
  return entries.map(entry => {
    const apa = previewSavedJournalCitation(entry, "apa7");
    const vancouver = previewSavedJournalCitation(entry, "vancouver");
    if (!apa.ok || !vancouver.ok || entry.publication_year === null) {
      throw new Error("Cannot format " + entry.doi + ": complete journal metadata and publication year required. Select other references or use BibTeX/RIS.");
    }
    return {
      doi: entry.doi, title: entry.title, year: entry.publication_year,
      authorKey: entry.authors.map(a => (a.literal_name || a.family_name || "").trim() + " " + (a.given_name || "").trim()).join("\u001f"),
      apa7: apa.text, vancouver: vancouver.text,
      spans: { apa7: apa.spans, vancouver: vancouver.spans },
      warnings: { apa7: apa.warnings, vancouver: vancouver.warnings },
    };
  });
}

export function exportSavedDocx(projectId: string, entries: readonly SavedCitation[], style: JournalCitationStyle): DocxArtifact {
  validateSelection(projectId, entries);
  return docxCollectionArtifact(savedDrafts(entries), style);
}
