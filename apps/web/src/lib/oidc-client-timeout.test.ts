import assert from "node:assert/strict";
import test from "node:test";

import { OIDC_HTTP_TIMEOUT_SECONDS, discoverProvider } from "./oidc-client.ts";
import { REFRESH_LOCK_MILLISECONDS } from "./session-registry.ts";

type Settings = Parameters<typeof discoverProvider>[0];

test("identity-provider calls time out in seconds, well inside the refresh lock", async () => {
  // openid-client interprets `timeout` as SECONDS. 5000 would mean 83 minutes.
  assert.ok(Number.isInteger(OIDC_HTTP_TIMEOUT_SECONDS));
  assert.ok(OIDC_HTTP_TIMEOUT_SECONDS >= 1 && OIDC_HTTP_TIMEOUT_SECONDS <= 10);
  // A refresh performs discovery and then the token grant, each bounded.
  assert.ok(2 * OIDC_HTTP_TIMEOUT_SECONDS * 1000 < REFRESH_LOCK_MILLISECONDS);

  const issuer = "https://idp.example.test/realms/evidenceos";
  const original = globalThis.fetch;
  globalThis.fetch = (async () => new Response(JSON.stringify({
    issuer,
    authorization_endpoint: issuer + "/auth",
    token_endpoint: issuer + "/token",
    jwks_uri: issuer + "/certs",
    response_types_supported: ["code"],
  }), { status: 200, headers: { "Content-Type": "application/json" } })) as typeof fetch;
  try {
    const config = await discoverProvider({
      issuer, clientId: "evidenceos-web", clientSecret: "test-only-client-secret",
    } as Settings);
    // The discovered configuration carries the timeout to the code exchange
    // and the refresh grant.
    assert.equal(config.timeout, OIDC_HTTP_TIMEOUT_SECONDS);
  } finally {
    globalThis.fetch = original;
  }
});
