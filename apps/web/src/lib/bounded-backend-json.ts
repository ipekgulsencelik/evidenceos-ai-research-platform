/** Shared BFF response limit; applies before JSON parsing, not after allocation. */
export const BACKEND_JSON_LIMIT = 16 * 1024 * 1024;
const MAX_FRAMES = 65536;

function discard(response: Response): void {
  // Do not let an uncooperative cancellation delay the request failure.
  void response.body?.cancel().catch(() => {});
}

export async function readBoundedBackendJson(response: Response, maxBytes = BACKEND_JSON_LIMIT): Promise<unknown> {
  const length = response.headers.get("content-length");
  const encoding = response.headers.get("content-encoding");
  if ((encoding !== null && encoding.trim().toLowerCase() !== "identity") ||
      (length !== null && (!/^\d{1,12}$/.test(length) || Number(length) > maxBytes))) {
    discard(response);
    throw new Error("Unexpected backend response framing.");
  }
  if (!response.body) throw new Error("Missing backend response body.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const parts: string[] = [];
  let actual = 0;
  let frames = 0;
  let complete = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      actual += value.byteLength;
      frames++;
      if (actual > maxBytes || frames > MAX_FRAMES) throw new Error("Backend response exceeds budget.");
      parts.push(decoder.decode(value, { stream: true }));
    }
    complete = true;
    if (length !== null && actual !== Number(length)) throw new Error("Unexpected backend response length.");
    parts.push(decoder.decode());
    return JSON.parse(parts.join("")) as unknown;
  } finally {
    if (!complete) void reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
