import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import { dirname, join, sep } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { BACKEND_TIMEOUT_MS, callBackend, gatewayResponseHeaders } from "./server-proxy.ts";
import { BACKEND_JSON_LIMIT } from "./bounded-backend-json";

const original = globalThis.fetch;
const previousURL = process.env.BACKEND_API_URL;

test.after(() => {
  globalThis.fetch = original;
  if (previousURL === undefined) delete process.env.BACKEND_API_URL;
  else process.env.BACKEND_API_URL = previousURL;
});

test("returns upstream JSON while hiding upstream URL from clients", async () => {
  process.env.BACKEND_API_URL = "http://api:8000";
  let requested = "";
  globalThis.fetch = async (input) => {
    requested = String(input);
    return new Response(JSON.stringify([{ title: "Verified work" }]), {
      status: 200,
      headers: { "Content-Type": "application/json" },
    });
  };
  const result = await callBackend("/api/v1/academic/works?query=research");
  assert.equal(requested, "http://api:8000/api/v1/academic/works?query=research");
  assert.equal(result.status, 200);
  assert.deepEqual(result.body, [{ title: "Verified work" }]);
});

test("preserves expected error status and detail", async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "OpenAlex API key is not configured" }), { status: 503 });
  const result = await callBackend("/api/v1/academic/works?query=research");
  assert.equal(result.status, 503);
  assert.deepEqual(result.body, { detail: "OpenAlex API key is not configured" });
});

test("maps network failures and invalid responses to 502", async () => {
  globalThis.fetch = async () => { throw new Error("network disconnected"); };
  assert.equal((await callBackend("/api/v1/academic/works")).status, 502);
  globalThis.fetch = async () => new Response("upstream html error", { status: 200 });
  assert.equal((await callBackend("/api/v1/academic/works")).status, 502);
});

test("forwards only validated Retry-After for rate limiting or temporary outages", async () => {
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Too many requests" }), {
    status: 429,
    headers: { "Retry-After": "37", "X-Internal-Secret": "do-not-forward" },
  });
  const quota = await callBackend("/api/v1/projects");
  assert.equal(quota.status, 429);
  assert.equal(quota.retryAfterSeconds, 37);
  assert.deepEqual(gatewayResponseHeaders(quota), {
    "Cache-Control": "no-store",
    "Retry-After": "37",
  });

  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Temporarily unavailable" }), {
    status: 503, headers: { "Retry-After": "5" },
  });
  const unavailable = await callBackend("/api/v1/projects");
  assert.equal(unavailable.retryAfterSeconds, 5);
  assert.equal(gatewayResponseHeaders(unavailable)["Retry-After"], "5");
});

test("invalid or out-of-range retry hints are never reflected to browser clients", async () => {
  for (const bad of ["0", "-1", "86401", "12.5", "Mon, 01 Jan 2030 00:00:00 GMT", "999999"]) {
    globalThis.fetch = async () => new Response(JSON.stringify({ detail: "Too many requests" }), {
      status: 429, headers: { "Retry-After": bad },
    });
    const result = await callBackend("/api/v1/projects");
    assert.equal(gatewayResponseHeaders(result)["Retry-After"], undefined);
  }
  globalThis.fetch = async () => new Response(JSON.stringify({ detail: "OK" }), {
    status: 200, headers: { "Retry-After": "42" },
  });
  const success = await callBackend("/api/v1/projects");
  assert.equal(success.retryAfterSeconds, undefined);
  assert.equal(gatewayResponseHeaders(success)["Retry-After"], undefined);
});

test("each call uses the timeout its caller declares, standard by default", async () => {
  process.env.BACKEND_API_URL = "http://api:8000";
  globalThis.fetch = async () => Response.json([]);
  const realTimeout = AbortSignal.timeout;
  const requested: number[] = [];
  AbortSignal.timeout = (ms: number) => { requested.push(ms); return realTimeout(ms); };
  try {
    await callBackend("/api/v1/projects");
    await callBackend("/api/v1/evidence/assess", { method: "POST" });
    await callBackend("/api/v1/projects", undefined, { timeout: "aiAnalysis" });
    await callBackend("/api/v1/x/semantic-gaps", undefined, { timeout: "standard" });
  } finally {
    AbortSignal.timeout = realTimeout;
  }
  // The URL never influences the budget; only the declared option does.
  assert.deepEqual(requested, [30000, 30000, 90000, 30000]);
  assert.deepEqual(BACKEND_TIMEOUT_MS, { standard: 30000, aiAnalysis: 90000 });
});

// Reviewed contract: route handlers that wait on an AI provider. Changing this
// set requires adding or removing `{ timeout: "aiAnalysis" }` deliberately.
const EXPECTED_AI_ANALYSIS_ROUTES = [
  "evidence/assess",
  "literature/analyze-pdf",
  "projects/[projectId]/literature/[entryId]/methodology-review",
  "projects/[projectId]/literature/analyze-pdf",
  "projects/[projectId]/semantic-gaps",
];

test("long AI timeouts are declared by exactly the expected route handlers", async () => {
  const root = fileURLToPath(new URL("../app/api/", import.meta.url));
  const declared: string[] = [];
  let backendCallers = 0;
  for (const file of await readdir(root, { recursive: true })) {
    if (!file.endsWith("route.ts")) continue;
    const source = await readFile(join(root, file), "utf8");
    if (source.includes("callBackend(")) backendCallers += 1;
    const uses = source.match(/timeout:\s*"aiAnalysis"/g)?.length ?? 0;
    assert.ok(uses <= 1, `${file} declares aiAnalysis more than once`);
    if (uses === 1) declared.push(dirname(file).split(sep).join("/"));
  }
  assert.ok(backendCallers > 15, "route discovery found the API handlers");
  assert.deepEqual(declared.sort(), EXPECTED_AI_ANALYSIS_ROUTES);
});


test("gateway requests identity encoding and maps excessive responses to generic 502", async () => {
  let cancelled = false;
  globalThis.fetch = async (_input, init) => {
    assert.equal(new Headers(init?.headers).get("accept-encoding"), "identity");
    return new Response(new ReadableStream<Uint8Array>({
      cancel() { cancelled = true; },
    }), { headers: { "Content-Length": String(BACKEND_JSON_LIMIT + 1) } });
  };
  const result = await callBackend("/api/v1/projects");
  assert.equal(result.status, 502);
  assert.deepEqual(result.body, { detail: "Unexpected response from research service." });
  assert.ok(cancelled);
  assert.equal(gatewayResponseHeaders(result)["Cache-Control"], "no-store");
});

test("204 delete response remains bodyless and successful", async () => {
  globalThis.fetch = async () => new Response(null, { status: 204 });
  const result = await callBackend("/api/v1/projects/example/citations", { method: "DELETE" });
  assert.equal(result.status, 204);
});
