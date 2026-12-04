import test from "node:test";
import assert from "node:assert/strict";
import { EXPORT_INPUT_LIMIT, assertSingleDraftRenderBudget } from "./export-budget";
import { exportSavedCitations, exportSavedDocx, type SavedExportFormat } from "./saved-citation-export";
import { collectionArtifact, journalDraftArtifact } from "./citation-download";
import { richCollectionArtifact, richJournalArtifact } from "./rich-citation";
import { docxCollectionArtifact } from "./docx-citation";
import type { CitationEntry } from "./citation-collection";
import type { JournalCitationPreview } from "./journal-citation";
import type { SavedCitation } from "./saved-citations";

const project = "11111111-1111-4111-8111-111111111111";
const saved: SavedCitation = {
  project_id: project, doi: "10.1234/resource-budget", title: "Study", publication_year: 2025,
  authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
  verified_at: "2026-12-04T10:00:00Z", publication_type: "journal-article", journal: "Journal",
};
function draft(text: string): CitationEntry {
  return { doi: saved.doi, title: saved.title, year: 2025, authorKey: "Example Ada",
    apa7: text, vancouver: text, spans: { apa7: [{ text }], vancouver: [{ text }] },
    warnings: { apa7: [], vancouver: [] } };
}

test("saved export rejects individually valid but collectively excessive author metadata in every format", () => {
  const authors = Array.from({ length: 600 }, () => ({
    given_name: "Ada", family_name: "&".repeat(500), literal_name: null, orcid: null,
  }));
  const oversized = { ...saved, authors };
  const formats: SavedExportFormat[] = ["apa7-txt", "apa7-html", "vancouver-txt", "vancouver-html", "bibtex", "ris"];
  for (const format of formats) {
    assert.throws(() => exportSavedCitations(project, [oversized], format), /input work limit/);
  }
  for (const style of ["apa7", "vancouver"] as const) {
    assert.throws(() => exportSavedDocx(project, [oversized], style), /input work limit/);
  }
  // Normal long scientific bylines remain usable; no arbitrary author truncation.
  const moderate = { ...saved, authors: Array.from({ length: 600 }, () => saved.authors[0]) };
  assert.match(exportSavedCitations(project, [moderate], "ris").text, /AU  - Example, Ada/);
});

test("collection and single draft budgets reject text and fragment amplification before rendering", () => {
  const large = draft("&".repeat(EXPORT_INPUT_LIMIT));
  for (const render of [collectionArtifact, richCollectionArtifact, docxCollectionArtifact]) {
    assert.throws(() => render([large], "apa7"), /input work limit/);
    const many = { ...draft("x"), spans: { apa7: Array(65).fill({ text: "" }), vancouver: [{ text: "x" }] } };
    assert.throws(() => render([many], "apa7"), /fragment limit/);
  }
  const preview: JournalCitationPreview = { ok: true, text: large.apa7, spans: large.spans.apa7, warnings: [] };
  for (const render of [journalDraftArtifact, richJournalArtifact]) {
    assert.throws(() => render(preview, "apa7"), /input work limit/);
  }
  assert.doesNotThrow(() => assertSingleDraftRenderBudget([], [], "x".repeat(EXPORT_INPUT_LIMIT)));
  assert.throws(() => assertSingleDraftRenderBudget([], [], "x".repeat(EXPORT_INPUT_LIMIT + 1)), /input work limit/);
});

test("DOCX escaping preserves supplementary Unicode and replaces invalid XML characters", () => {
  const text = "Science 🧪 & < > \" ' " + String.fromCharCode(0, 0xd800, 0xfffe) + "\t\n";
  const output = new TextDecoder().decode(docxCollectionArtifact([draft(text)], "apa7").bytes);
  assert.ok(output.includes("Science 🧪 &amp; &lt; &gt; &quot; &apos; \ufffd\ufffd\ufffd\t\n"));
  assert.ok(!output.includes("Science 🧪 & <"));
});
