import { test } from "node:test";
import assert from "node:assert/strict";
import { normalizeSavedDoi, parseSavedCitationRequest, isSavedCitationList, filterSavedCitations, type SavedCitation } from "./saved-citations";

const project = "11111111-1111-4111-8111-111111111111";
const other = "22222222-2222-4222-8222-222222222222";
const entry: SavedCitation = {
  project_id: project, doi: "10.1234/example", title: "Adolescent health", publication_year: 2025,
  authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
  verified_at: "2026-12-02T10:00:00Z",
};

test("canonical DOI and strict save request", () => {
  assert.equal(normalizeSavedDoi("https://doi.org/10.1234/EXAMPLE"), entry.doi);
  assert.equal(normalizeSavedDoi("https://elsewhere.example/10.1234/x"), null);
  assert.equal(normalizeSavedDoi("10.1234/a b"), null);
  assert.deepEqual(parseSavedCitationRequest({ doi: entry.doi, expected_title: " Adolescent health " }),
    { doi: entry.doi, expected_title: entry.title });
  assert.equal(parseSavedCitationRequest({ doi: entry.doi, expected_title: "" }), null);
  assert.equal(parseSavedCitationRequest({ doi: entry.doi, expected_title: entry.title, verified: true }), null);
});

test("rejects cross-project, duplicate and malformed snapshots", () => {
  assert.ok(isSavedCitationList([entry], project));
  assert.ok(!isSavedCitationList([entry], other));
  assert.ok(!isSavedCitationList([entry, entry], project));
  assert.ok(!isSavedCitationList([{ ...entry, authors: [] }], project));
  assert.ok(!isSavedCitationList([{ ...entry, verified_at: "invalid" }], project));
  assert.ok(!isSavedCitationList([{ ...entry, publication_year: 0 }], project));
});

test("filters by DOI, title and structured author name", () => {
  for (const query of ["EXAMPLE", "adolescent", "Ada"]) assert.deepEqual(filterSavedCitations([entry], query), [entry]);
  assert.deepEqual(filterSavedCitations([entry], "no match"), []);
});


test("accepts legacy and enriched snapshots; rejects malformed optional fields", () => {
  assert.ok(isSavedCitationList([{ ...entry, journal: null, pages: null }], project));
  assert.ok(isSavedCitationList([{ ...entry, publication_type: "journal-article", journal: "Example Journal", volume: "12", issue: "3", pages: "e10–e15", article_number: "1001" }], project));
  assert.ok(!isSavedCitationList([{ ...entry, volume: 12 }], project));
  assert.ok(!isSavedCitationList([{ ...entry, journal: "x".repeat(501) }], project));
  assert.ok(!isSavedCitationList([{ ...entry, pages: "" }], project));
});
