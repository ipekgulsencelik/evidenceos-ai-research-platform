import assert from "node:assert/strict";
import test from "node:test";
import { BACKEND_JSON_LIMIT, readBoundedBackendJson } from "./bounded-backend-json";

test("valid JSON at exact byte boundary preserves split multibyte Unicode", async () => {
  const expected = { title: "Araştırma 🧪" };
  const bytes = new TextEncoder().encode(JSON.stringify(expected));
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const response = new Response(stream, { headers: { "Content-Length": String(bytes.length) } });
  assert.deepEqual(await readBoundedBackendJson(response, bytes.length), expected);
});

test("oversized streams are cancelled even when length is absent or understated", async () => {
  for (const headers of [undefined, { "Content-Length": "1" }]) {
    let cancelled = false;
    let reads = 0;
    const stream = new ReadableStream<Uint8Array>({
      pull(controller) { reads++; controller.enqueue(new Uint8Array(6)); },
      cancel() { cancelled = true; },
    });
    await assert.rejects(readBoundedBackendJson(new Response(stream, { headers }), 10), /budget/);
    assert.ok(cancelled);
    assert.ok(reads <= 3);
  }
});

test("invalid length and unexpected content encoding are rejected before reading", async () => {
  const invalidHeaders: HeadersInit[] = [
    { "Content-Length": "11" }, { "Content-Length": "1, 2" }, { "Content-Length": "-1" },
    { "Content-Encoding": "gzip" }, { "Content-Encoding": "br" },
  ];
  for (const headers of invalidHeaders) {
    let cancelled = false;
    const stream = new ReadableStream<Uint8Array>({ cancel() { cancelled = true; } });
    await assert.rejects(readBoundedBackendJson(new Response(stream, { headers }), 10), /framing/);
    assert.ok(cancelled);
  }
});

test("incomplete lengths, missing bodies, malformed JSON and invalid UTF-8 fail closed", async () => {
  await assert.rejects(readBoundedBackendJson(new Response("{}", { headers: { "Content-Length": "3" } })), /length/);
  await assert.rejects(readBoundedBackendJson(new Response(null)), /Missing/);
  await assert.rejects(readBoundedBackendJson(new Response("{")));
  await assert.rejects(readBoundedBackendJson(new Response(Uint8Array.of(0xff))));
  assert.equal(BACKEND_JSON_LIMIT, 16 * 1024 * 1024);
});

test("empty chunks cannot bypass the independent frame limit", async () => {
  let cancelled = false;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) { controller.enqueue(new Uint8Array()); },
    cancel() { cancelled = true; },
  });
  await assert.rejects(readBoundedBackendJson(new Response(stream), 10), /budget/);
  assert.ok(cancelled);
});
