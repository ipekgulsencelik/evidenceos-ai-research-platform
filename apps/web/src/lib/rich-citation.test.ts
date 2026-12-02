import { test } from "node:test";
import assert from "node:assert/strict";
import { previewJournalCitation } from "./journal-citation";
import { richJournalArtifact, richCollectionArtifact } from "./rich-citation";
import { addCitation } from "./citation-collection";
import type { AcademicWork, CitationCheck } from "./academic";

const work: AcademicWork = {
  source_id: "W1", title: 'Article <script>alert("x")</script>', doi: "10.1234/p1",
  publication_year: 2025, authors: ["Example"], source_url: "https://doi.org/10.1234/p1",
  publication_type: "article", journal: "Journal & Health", volume: "12", issue: "3", first_page: "5", last_page: "8",
};
const check: CitationCheck = {
  doi: "10.1234/p1", status: "verified",
  metadata: { doi: "10.1234/p1", title: work.title, publication_year: 2025, source_url: work.source_url },
  crossref_authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
};
test("APA spans retain text and italicize journal and volume, not issue", () => {
  const preview = previewJournalCitation(work, check, "apa7");
  assert.ok(preview.ok);
  assert.equal(preview.spans.map(span => span.text).join(""), preview.text);
  const result = richJournalArtifact(preview, "apa7");
  assert.equal(result.filename, "evidenceos-apa7-citation-draft.html");
  assert.equal(result.mimeType, "text/html;charset=utf-8");
  assert.match(result.text, /<em>Journal &amp; Health, 12<\/em>\(3\)/);
  assert.match(result.text, /text-indent:-0.5in/);
  assert.match(result.text, /&lt;script&gt;/);
  assert.doesNotMatch(result.text, /<script>/);
  assert.match(result.text, /manual review required/);
});
test("HTML escapes warnings and all text, without executable markup", () => {
  const result = richJournalArtifact({ ok: true, text: '<img src=x>', spans: [{text: '<img src=x>'}], warnings: ['<iframe> & "'] }, "vancouver");
  assert.match(result.text, /&lt;img src=x&gt;/);
  assert.match(result.text, /&lt;iframe&gt; &amp; &quot;/);
  assert.doesNotMatch(result.text, /<(img|iframe|script)\b/);
  assert.throws(() => richJournalArtifact({ok:false, reason:"invalid"}, "apa7"));
});
test("collection HTML retains Vancouver order and review notes", () => {
  const first = addCitation([], work, check);
  assert.ok(first.ok);
  const second = addCitation(first.entries, {...work, doi:"10.1234/p2", source_id:"W2"}, {...check, doi:"10.1234/p2", metadata:{...check.metadata!,doi:"10.1234/p2"}});
  assert.ok(second.ok);
  const result = richCollectionArtifact(second.entries, "vancouver");
  assert.match(result.text, />1\. Example A/);
  assert.match(result.text, />2\. Example A/);
  assert.doesNotMatch(result.text, /<em>/);
  assert.match(result.text, /Review notes/);
  assert.throws(() => richCollectionArtifact([], "apa7"));
});
