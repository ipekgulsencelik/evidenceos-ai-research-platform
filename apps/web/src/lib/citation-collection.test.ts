import { test } from "node:test";
import assert from "node:assert/strict";
import type { AcademicWork, CitationCheck } from "./academic";
import { addCitation, removeCitation, orderCitations, renderCitationCollection, type CitationEntry } from "./citation-collection";
import { collectionArtifact } from "./citation-download";

function fixture(id: number, family: string, year = 2025): [AcademicWork, CitationCheck] {
  const doi = "10.1234/p" + id;
  const work: AcademicWork = {
    source_id: "W" + id, title: "Article " + id, doi, publication_year: year, authors: [family],
    source_url: "https://doi.org/" + doi, publication_type: "article", journal: "Journal",
    volume: "2", issue: "1", first_page: "1", last_page: "5",
  };
  const check: CitationCheck = {
    doi, status: "verified", metadata: { doi, title: work.title, publication_year: year, source_url: work.source_url },
    crossref_authors: [{ given_name: "Ada", family_name: family, literal_name: null, orcid: null }],
  };
  return [work, check];
}
function append(entries: readonly CitationEntry[], id: number, family: string, year?: number): readonly CitationEntry[] {
  const result = addCitation(entries, ...fixture(id, family, year));
  assert.ok(result.ok);
  return result.entries;
}
test("collection is immutable and rejects duplicate normalized DOI", () => {
  const first = append([], 1, "Zeta");
  const second = append(first, 2, "Alpha");
  assert.equal(first.length, 1);
  assert.equal(second.length, 2);
  assert.equal(addCitation(second, ...fixture(1, "Zeta")).ok, false);
  assert.equal(removeCitation(second, "10.1234/p1").length, 1);
});
test("rejects unsupported or inconsistent records and missing authors", () => {
  const [work, check] = fixture(1, "Alpha");
  assert.equal(addCitation([], {...work, publication_type: "book"}, check).ok, false);
  assert.equal(addCitation([], work, {...check, crossref_authors: []}).ok, false);
  assert.equal(addCitation([], {...work, title: "Other"}, check).ok, false);
});
test("APA orders authors and years; Vancouver preserves insertion order", () => {
  const entries = append(append(append([], 1, "Zeta"), 2, "Alpha", 2025), 3, "Alpha", 2020);
  assert.deepEqual(orderCitations(entries, "apa7").map(e => e.doi), ["10.1234/p3", "10.1234/p2", "10.1234/p1"]);
  assert.deepEqual(orderCitations(entries, "vancouver").map(e => e.doi), ["10.1234/p1", "10.1234/p2", "10.1234/p3"]);
  const result = collectionArtifact(entries, "vancouver");
  assert.equal(result.filename, "evidenceos-vancouver-reference-list-draft.txt");
  assert.match(result.text, /1\. Zeta A/);
  assert.match(result.text, /2\. Alpha A/);
  assert.match(result.text, /Review notes:/);
  assert.match(result.text, /insertion order/);
  assert.match(renderCitationCollection(entries, "apa7"), /same-author\/year suffixes/);
});
test("enforces collection limit and refuses invalid exports", () => {
  let entries: readonly CitationEntry[] = [];
  for (let i = 0; i < 25; i++) entries = append(entries, i, "Alpha");
  assert.equal(addCitation(entries, ...fixture(26, "Beta")).ok, false);
  assert.throws(() => renderCitationCollection([], "apa7"), /1–25/);
  assert.throws(() => renderCitationCollection([entries[0], entries[0]], "vancouver"), /unique/);
  assert.throws(() => renderCitationCollection(entries, "__proto__" as "apa7"), /Unsupported/);
});
