import { test } from "node:test";
import assert from "node:assert/strict";
import { exportBibliography } from "./bibliography";
import type { AcademicWork } from "./academic";

const work: AcademicWork = {
  source_id: "https://openalex.org/W1", title: "Research & health", doi: "https://doi.org/10.1234/Test",
  publication_year: 2025, authors: ["Ada Example", "Özlem Örnek"], source_url: "https://openalex.org/W1",
};

test("RIS preserves available metadata and avoids invented publication type", () => {
  const result = exportBibliography([work], "ris");
  assert.match(result, /^TY  - GEN\r\nTI  - Research & health/);
  assert.ok(result.includes("AU  - Özlem Örnek\r\n"));
  assert.ok(result.includes("DO  - 10.1234/test\r\n"));
  assert.ok(result.endsWith("ER  - \r\n"));
  assert.ok(!result.includes("JO  -"));
});
test("BibTeX escapes special characters and preserves display names", () => {
  const result = exportBibliography([work], "bibtex");
  assert.ok(result.startsWith("@misc{evidenceos1,"));
  assert.ok(result.includes("Research \\& health"));
  assert.ok(result.includes("{Ada Example} and {Özlem Örnek}"));
  assert.ok(!result.includes("journal ="));
});
test("deduplicates normalized DOI and source ID", () => {
  const result = exportBibliography([work, {...work, source_id: "other", doi: "10.1234/test"}, {...work, doi: null}], "ris");
  assert.equal(result.match(/TY  - GEN/g)?.length, 1);
});
test("omits missing or unsafe metadata and neutralizes line injection", () => {
  const result = exportBibliography([{...work, title: "Title\nER  - ", authors: [], publication_year: null, doi: "invalid", source_url: "javascript:alert(1)"}], "ris");
  assert.ok(result.includes("TI  - Title ER -\r\n"));
  assert.equal(result.match(/\r\nER  - /g)?.length, 1);
  assert.ok(!/\r\n(?:DO|PY|AU|UR)  - /.test(result));
});
test("rejects excessive record counts and handles empty results", () => {
  assert.throws(() => exportBibliography(Array(26).fill(work), "ris"));
  assert.equal(exportBibliography([], "bibtex"), "");
});

test("exports supplied journal metadata without guessing author structure", () => {
  const article = {...work, publication_type: "article", journal: "Example & Journal", volume: "12", issue: "3", first_page: "e10", last_page: "e15"};
  const ris = exportBibliography([article], "ris");
  assert.ok(ris.startsWith("TY  - JOUR"));
  assert.ok(ris.includes("JO  - Example & Journal\r\n"));
  assert.ok(ris.includes("SP  - e10\r\nEP  - e15\r\n"));
  const bib = exportBibliography([article], "bibtex");
  assert.ok(bib.startsWith("@article"));
  assert.ok(bib.includes("pages = {e10--e15}"));
  assert.ok(bib.includes("number = {3}"));
});

test("formatter strategies reject inherited and unsupported registry keys", () => {
  for (const format of ["toString", "__proto__", "apa"]) {
    assert.throws(() => exportBibliography([work], format as "ris"), /Unsupported bibliography format/);
  }
});
test("each strategy preserves batch separators and deterministic keys", () => {
  const second = {...work, source_id: "https://openalex.org/W2", doi: "10.1234/second"};
  const bib = exportBibliography([work, second], "bibtex");
  assert.ok(bib.includes("}\n\n@misc{evidenceos2,"));
  const ris = exportBibliography([work, second], "ris");
  assert.ok(ris.includes("ER  - \r\n\r\nTY  - GEN"));
});
