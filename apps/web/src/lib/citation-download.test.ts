import { test } from "node:test";
import assert from "node:assert/strict";
import { bibliographyArtifact, journalDraftArtifact } from "./citation-download";

test("bibliography keeps existing filenames, UTF-8 and exact payload", () => {
  const text = "Örnek\r\n";
  assert.deepEqual(bibliographyArtifact(text, "ris"), {
    filename: "evidenceos-references.ris", text, mimeType: "text/plain;charset=utf-8",
  });
  assert.equal(bibliographyArtifact(text, "bibtex").filename, "evidenceos-references.bib");
});
test("journal drafts retain review notes in the downloaded text", () => {
  for (const style of ["apa7", "vancouver"] as const) {
    const result = journalDraftArtifact({ok: true, text: "Örnek citation.", spans: [{text: "Örnek citation."}], warnings: ["Check original."]}, style);
    assert.equal(result.filename, "evidenceos-" + style + "-citation-draft.txt");
    assert.match(result.text, /^REFERENCE DRAFT — MANUAL REVIEW REQUIRED/);
    assert.ok(result.text.includes("\n\nÖrnek citation.\n\n"));
    assert.ok(result.text.includes("- Check original."));
  }
});
test("rejects missing or unsupported exports", () => {
  assert.throws(() => bibliographyArtifact(" ", "ris"), /No usable/);
  assert.throws(() => bibliographyArtifact("x", "__proto__" as "ris"), /Unsupported/);
  assert.throws(() => journalDraftArtifact({ok: false, reason: "Missing authors"}, "apa7"), /usable/);
  assert.throws(() => journalDraftArtifact({ok: true, text: "x", spans: [{text: "x"}], warnings: []}, "bad" as "apa7"), /Unsupported/);
});
test("limits UTF-8 payload bytes, not just characters", () => {
  assert.equal(bibliographyArtifact("a".repeat(4 * 1024 * 1024), "ris").text.length, 4 * 1024 * 1024);
  assert.throws(() => bibliographyArtifact("é".repeat(2 * 1024 * 1024 + 1), "ris"), /4 MiB/);
  assert.throws(() => bibliographyArtifact("a".repeat(4 * 1024 * 1024 + 1), "ris"), /4 MiB/);
});
