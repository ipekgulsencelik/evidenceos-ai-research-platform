import { test } from "node:test";
import assert from "node:assert/strict";
import type { AcademicWork, CitationCheck, CitationAuthor } from "./academic";
import { previewJournalCitation } from "./journal-citation";

const work: AcademicWork = {
  source_id: "W1", title: "Research and health", doi: "https://doi.org/10.1234/Test",
  publication_year: 2025, authors: ["Ada Example", "Research Group"],
  source_url: "https://openalex.org/W1", publication_type: "article", journal: "Example Journal",
  volume: "12", issue: "2", first_page: "10", last_page: "15",
};
const person: CitationAuthor = { given_name: "Ada Marie", family_name: "Example", literal_name: null, orcid: null };
const group: CitationAuthor = { given_name: null, family_name: null, literal_name: "Research Group", orcid: null };
const check: CitationCheck = {
  doi: "10.1234/test", status: "verified",
  metadata: { doi: "10.1234/test", title: "Research and health", publication_year: 2025, source_url: "https://doi.org/10.1234/test" },
  crossref_authors: [person, group],
};
test("APA journal draft preserves individual and group author order", () => {
  const result = previewJournalCitation(work, check, "apa7");
  assert.ok(result.ok);
  assert.equal(result.text, "Example, A. M., & Research Group. (2025). Research and health. Example Journal, 12(2), 10–15. https://doi.org/10.1234/test");
  assert.ok(result.warnings.some(w => w.includes("italics")));
});
test("Vancouver draft keeps full journal title and flags manual review", () => {
  const result = previewJournalCitation(work, check, "vancouver");
  assert.ok(result.ok);
  assert.equal(result.text, "Example AM, Research Group. Research and health. Example Journal. 2025;12(2):10-15. doi: 10.1234/test.");
  assert.ok(result.warnings.some(w => w.includes("abbreviation")));
});
test("APA uses first 19 and last author when over 20", () => {
  const authors = Array.from({length: 21}, (_, i) => ({...person, family_name: "Author" + (i+1)}));
  const result = previewJournalCitation(work, {...check, crossref_authors: authors}, "apa7");
  assert.ok(result.ok);
  assert.match(result.text, /Author19, A\. M\., \. \. \. Author21/);
  assert.ok(!result.text.includes("Author20"));
});
test("refuses missing authors, nonarticles, mismatches and unsupported style", () => {
  for (const result of [
    previewJournalCitation(work, {...check, crossref_authors: []}, "apa7"),
    previewJournalCitation({...work, publication_type: "book"}, check, "apa7"),
    previewJournalCitation({...work, doi: "10.1234/other"}, check, "apa7"),
    previewJournalCitation({...work, title: "Research and health."}, check, "apa7"),
    previewJournalCitation({...work, publication_year: 2024}, check, "apa7"),
    previewJournalCitation(work, {...check, status: "title_mismatch"}, "vancouver"),
    previewJournalCitation(work, check, "__proto__" as "apa7"),
  ]) assert.equal(result.ok, false);
});
test("does not invent missing fields and flags omissions", () => {
  const result = previewJournalCitation({...work, volume: null, issue: null, first_page: null, last_page: null}, check, "apa7");
  assert.ok(result.ok);
  assert.match(result.text, /Example Journal\. https:/);
  assert.ok(result.warnings.some(w => w.includes("unavailable")));
});
test("joined initials keep every letter; hyphenated names keep the hyphen", () => {
  const authors: CitationAuthor[] = [
    { given_name: "J.A.", family_name: "Smith", literal_name: null, orcid: null },
    { given_name: "J. R. R.", family_name: "Tolkien", literal_name: null, orcid: null },
    { given_name: "Jean-Paul", family_name: "Sartre", literal_name: null, orcid: null },
  ];
  const apa = previewJournalCitation(work, {...check, crossref_authors: authors}, "apa7");
  assert.ok(apa.ok);
  assert.match(apa.text, /^Smith, J\. A\., Tolkien, J\. R\. R\., & Sartre, J\.-P\. \(2025\)/);
  const vancouver = previewJournalCitation(work, {...check, crossref_authors: authors}, "vancouver");
  assert.ok(vancouver.ok);
  assert.match(vancouver.text, /^Smith JA, Tolkien JR, Sartre JP\. /);
});
test("provider markup and entities never reach the draft", () => {
  const marked = "Growth of <i>Escherichia coli</i> in H<sub>2</sub>O &amp; <jats:italic>yeast</jats:italic>";
  const withMarkup = {...work, title: marked, journal: "Cells &amp; Tissues"};
  const both = previewJournalCitation(withMarkup, {...check, metadata: {...check.metadata!, title: marked}}, "apa7");
  assert.ok(both.ok);
  assert.match(both.text, /\. Growth of Escherichia coli in H2O & yeast\. Cells & Tissues, 12\(2\)/);
  assert.ok(!/[<>]|&amp;/.test(both.text));
  // Markup on one side only is still the same title.
  const oneSide = previewJournalCitation(withMarkup,
    {...check, metadata: {...check.metadata!, title: "Growth of Escherichia coli in H2O & yeast"}}, "vancouver");
  assert.ok(oneSide.ok);
  assert.match(oneSide.text, /Growth of Escherichia coli in H2O & yeast\./);
});
test("a literal comparison sign in a title is kept, not taken for markup", () => {
  const title = "Outcomes when x < 5 and y > 3";
  const result = previewJournalCitation({...work, title}, {...check, metadata: {...check.metadata!, title}}, "apa7");
  assert.ok(result.ok);
  assert.match(result.text, /Outcomes when x < 5 and y > 3\./);
});
test("a last page alone is not printed as the article's page", () => {
  const result = previewJournalCitation({...work, first_page: null, last_page: "15"}, check, "apa7");
  assert.ok(result.ok);
  assert.match(result.text, /Example Journal, 12\(2\)\. https:/);
  assert.ok(result.warnings.some(w => w.includes("unavailable")));
  const vancouver = previewJournalCitation({...work, first_page: null, last_page: "15"}, check, "vancouver");
  assert.ok(vancouver.ok);
  assert.match(vancouver.text, /2025;12\(2\)\. doi:/);
  const single = previewJournalCitation({...work, first_page: "e123", last_page: null}, check, "apa7");
  assert.ok(single.ok);
  assert.match(single.text, /12\(2\), e123\. https:/);
});
test("an issue without a volume is formatted per style", () => {
  const issueOnly = {...work, volume: null};
  const apa = previewJournalCitation(issueOnly, check, "apa7");
  assert.ok(apa.ok);
  assert.match(apa.text, /Example Journal, \(2\), 10–15\. https:/);
  assert.ok(apa.warnings.some(w => w.includes("unavailable")));
  // NLM (Citing Medicine) form for a missing volume: year;(issue):pages.
  const vancouver = previewJournalCitation(issueOnly, check, "vancouver");
  assert.ok(vancouver.ok);
  assert.match(vancouver.text, /2025;\(2\):10-15\. doi:/);
});
test("a verified DOI with a different title says why, not 'verify again'", () => {
  const result = previewJournalCitation({...work, title: "Research and health."}, check, "apa7");
  assert.equal(result.ok, false);
  assert.ok(!result.ok && /titles differ/.test(result.reason));
  const unverified = previewJournalCitation(work, {...check, status: "title_mismatch"}, "apa7");
  assert.ok(!unverified.ok && /verify its matching DOI/.test(unverified.reason));
});
test("DOI keeps its registered case and is percent-encoded only in the APA URL", () => {
  const sici = "10.1002/(SICI)1097-4636(199707)36:1<1::AID-JBM1>3.0.CO;2-T";
  const siciWork = {...work, doi: "https://doi.org/" + sici.toLowerCase()};
  const siciCheck = {...check, doi: sici, metadata: {...check.metadata!, doi: sici}};
  const apa = previewJournalCitation(siciWork, siciCheck, "apa7");
  assert.ok(apa.ok);
  assert.ok(apa.text.endsWith(
    " https://doi.org/10.1002/(SICI)1097-4636(199707)36:1%3C1::AID-JBM1%3E3.0.CO;2-T"));
  const vancouver = previewJournalCitation(siciWork, siciCheck, "vancouver");
  assert.ok(vancouver.ok);
  assert.ok(vancouver.text.endsWith(" doi: " + sici + "."));
});
test("letters that expand when uppercased are kept as one initial", () => {
  const authors: CitationAuthor[] = [{ given_name: "ßigrid", family_name: "Muster", literal_name: null, orcid: null },
    { given_name: "ömer Ali", family_name: "Şahin", literal_name: null, orcid: null }];
  const apa = previewJournalCitation(work, {...check, crossref_authors: authors}, "apa7");
  assert.ok(apa.ok);
  assert.match(apa.text, /^Muster, ß\., & Şahin, Ö\. A\. \(/);
  const vancouver = previewJournalCitation(work, {...check, crossref_authors: authors}, "vancouver");
  assert.ok(vancouver.ok);
  assert.match(vancouver.text, /^Muster ß, Şahin ÖA\. /);
});
