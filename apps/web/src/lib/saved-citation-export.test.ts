import test from "node:test";
import assert from "node:assert/strict";
import { exportSavedCitations } from "./saved-citation-export";
import { previewSavedJournalCitation } from "./journal-citation";
import type { SavedCitation } from "./saved-citations";

const project = "11111111-1111-4111-8111-111111111111";
const other = "22222222-2222-4222-8222-222222222222";
const entry: SavedCitation = {
  project_id: project, doi: "10.1234/example", title: "Adolescent health <script>alert(1)</script>",
  publication_year: 2025, authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
  verified_at: "2026-12-02T10:00:00Z", publication_type: "journal-article",
  journal: "Example Journal", volume: "12", issue: "3", pages: "e10–e15", article_number: "1001",
};

test("saved APA and Vancouver drafts reuse formatting and escape HTML", () => {
  const apa = exportSavedCitations(project, [entry], "apa7-html");
  assert.match(apa.text, /<em>Example Journal, 12<\/em>\(3\), e10–e15/);
  assert.ok(!apa.text.includes("<script>"));
  assert.ok(apa.text.includes("&lt;script&gt;"));
  assert.match(apa.text, /Both pages and article number/);
  assert.equal(apa.mimeType, "text/html;charset=utf-8");
  const second = { ...entry, doi: "10.1234/second", title: "Second paper" };
  const vancouver = exportSavedCitations(project, [second, entry], "vancouver-txt");
  assert.match(vancouver.text, /1\. Example A\. Second paper/);
  assert.match(vancouver.text, /2\. Example A\. Adolescent health/);
  // NLM page ranges use a hyphen, as in the live Vancouver preview.
  assert.match(vancouver.text, /12\(3\):e10-e15/);
});

test("missing journal or year blocks styled drafts without dropping entries", () => {
  const legacy = { ...entry, journal: null, publication_type: null, publication_year: null };
  assert.throws(() => exportSavedCitations(project, [entry, { ...legacy, doi: "10.1234/legacy" }], "apa7-txt"), /10\.1234\/legacy/);
  assert.match(exportSavedCitations(project, [legacy], "bibtex").text, /@misc/);
  assert.match(exportSavedCitations(project, [legacy], "ris").text, /TY  - GEN/);
});

test("machine formats preserve source page string and separate article number", () => {
  const bib = exportSavedCitations(project, [entry], "bibtex");
  assert.match(bib.text, /@article/);
  assert.match(bib.text, /author = \{\{Example\}, Ada\}/);
  assert.match(bib.text, /pages = \{e10–e15\}/);
  assert.match(bib.text, /note = \{Article number: 1001\}/);
  const ris = exportSavedCitations(project, [entry], "ris");
  assert.match(ris.text, /AU  - Example, Ada/);
  assert.match(ris.text, /SP  - e10–e15/);
  assert.match(ris.text, /N1  - Article number: 1001/);
  const articleOnly = { ...entry, pages: null };
  assert.match(exportSavedCitations(project, [articleOnly], "apa7-txt").text, /Article 1001/);
});

test("selection is bounded, unique and project scoped", () => {
  assert.throws(() => exportSavedCitations(project, [], "ris"));
  assert.throws(() => exportSavedCitations(project, [entry, entry], "ris"));
  assert.throws(() => exportSavedCitations(other, [entry], "ris"));
  assert.throws(() => exportSavedCitations(project, Array.from({ length: 26 }, (_, i) => ({ ...entry, doi: "10.1234/" + i })), "ris"));
});

test("stored page ranges use the style's dash; lists stay as reported", () => {
  const pagesOf = (pages: string, style: "apa7" | "vancouver") =>
    previewSavedJournalCitation({ ...entry, pages }, style);
  for (const [source, apa, vancouver] of [
    ["10-15", "10–15", "10-15"],
    ["10–15", "10–15", "10-15"],
    ["10 - 15", "10–15", "10-15"],
    ["S1-S9", "S1–S9", "S1-S9"],
    ["e10-e15", "e10–e15", "e10-e15"],
    ["10-15, 20-25", "10-15, 20-25", "10-15, 20-25"],
    ["e1234", "e1234", "e1234"],
  ]) {
    const a = pagesOf(source, "apa7"), v = pagesOf(source, "vancouver");
    assert.ok(a.ok && v.ok, source);
    assert.ok(a.text.includes("(3), " + apa + ". "), source + " -> " + a.text);
    assert.ok(v.text.includes("12(3):" + vancouver + ". "), source + " -> " + v.text);
  }
});
