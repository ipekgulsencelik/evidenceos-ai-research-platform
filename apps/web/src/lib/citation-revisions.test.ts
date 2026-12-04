import { test } from "node:test";
import assert from "node:assert/strict";
import { parseRefreshCitationRequest, isRefreshResponse, isCitationHistory, type VersionedCitation } from "./saved-citations";

const project = "11111111-1111-4111-8111-111111111111";
const old: VersionedCitation = {
  project_id: project, doi: "10.1234/revision", title: "Study", publication_year: 2025,
  authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
  verified_at: "2026-12-04T10:00:00.123456Z", revision: 1,
};
const request = { doi: old.doi, expected_title: old.title, expected_revision: 1, expected_verified_at: old.verified_at };
const next = { ...old, revision: 2, verified_at: "2026-12-04T10:00:00.123457Z", volume: "13" };

test("refresh request retains exact timestamp and rejects malformed or extra fields", () => {
  assert.deepEqual(parseRefreshCitationRequest(request), request);
  for (const value of [true, 0, 21, "1", 1.5]) assert.equal(parseRefreshCitationRequest({ ...request, expected_revision: value }), null);
  for (const value of [123, "2026-12-04T10:00:00", "invalid"]) assert.equal(parseRefreshCitationRequest({ ...request, expected_verified_at: value }), null);
  assert.equal(parseRefreshCitationRequest({ ...request, verified: true }), null);
});

test("refresh response guards identity and revision transitions", () => {
  assert.ok(isRefreshResponse(old, project, request));
  assert.ok(isRefreshResponse(next, project, request));
  assert.ok(!isRefreshResponse({ ...next, doi: "10.1234/other" }, project, request));
  assert.ok(!isRefreshResponse({ ...next, revision: 3 }, project, request));
  assert.ok(!isRefreshResponse({ ...next, verified_at: old.verified_at }, project, request));
  assert.ok(!isRefreshResponse(next, "22222222-2222-4222-8222-222222222222", request));
});

test("history must be scoped, contiguous, bounded and newest first", () => {
  assert.ok(isCitationHistory([], project, old.doi));
  assert.ok(isCitationHistory([next, old], project, old.doi));
  assert.ok(!isCitationHistory([old, next], project, old.doi));
  assert.ok(!isCitationHistory([next], project, old.doi));
  assert.ok(!isCitationHistory([old, old], project, old.doi));
  assert.ok(!isCitationHistory([old], project, "10.1234/other"));
  assert.ok(!isCitationHistory(Array(20).fill(old), project, old.doi));
});
