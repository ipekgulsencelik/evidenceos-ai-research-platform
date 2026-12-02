import assert from "node:assert/strict";
import test from "node:test";

import * as oidc from "openid-client";

import {
  providerLogoutUrl, revokeRefreshToken, validatedEndSessionEndpoint,
} from "./provider-logout.ts";
import type { BrowserOidcSettings } from "./oidc-client.ts";

const issuer = "https://idp.localhost:8443/realms/evidenceos-staging";
const logout = issuer + "/protocol/openid-connect/logout";
const settings: BrowserOidcSettings = {
  issuer, clientId: "evidenceos-web-staging", clientSecret: "secret-not-exposed",
  origin: "http://127.0.0.1:3101", callbackUrl: "http://127.0.0.1:3101/auth/callback",
  apiAudience: "evidenceos-api-staging", secureCookies: false,
  lifetimes: { idleSeconds: 1800, absoluteSeconds: 28800 },
  offlineAccess: false,
  offlineAccessPromptConsent: false,
};

test("only a trusted HTTPS end-session endpoint under the exact issuer is accepted", () => {
  assert.equal(validatedEndSessionEndpoint(issuer, logout)?.href, logout);
  for (const endpoint of [
    null, "", "http://idp.localhost:8443/realms/evidenceos-staging/logout",
    "https://evil.example/logout", "https://idp.localhost.evil.example/logout",
    "https://idp.localhost:8443/realms/other/logout",
    "https://idp.localhost:8443/realms/evidenceos-staging-evil/logout",
    "https://user@idp.localhost:8443/realms/evidenceos-staging/logout",
    logout + "?redirect=https://evil.example", logout + "#fragment",
    "//evil.example/logout", "/logout", "javascript:alert(1)",
  ]) {
    assert.equal(validatedEndSessionEndpoint(issuer, endpoint), null, String(endpoint));
  }
});

test("openid-client builds the standard client-id bound logout URL", () => {
  const config = new oidc.Configuration({
    issuer, authorization_endpoint: issuer + "/protocol/openid-connect/auth",
    token_endpoint: issuer + "/protocol/openid-connect/token",
    end_session_endpoint: logout,
  }, settings.clientId);
  const target = providerLogoutUrl(config, settings);
  assert.ok(target);
  const url = new URL(target);
  assert.equal(url.origin, "https://idp.localhost:8443");
  assert.equal(url.pathname, "/realms/evidenceos-staging/protocol/openid-connect/logout");
  assert.equal(url.searchParams.get("client_id"), settings.clientId);
  assert.equal(url.searchParams.has("id_token_hint"), false);
  assert.equal(url.searchParams.get("post_logout_redirect_uri"), settings.origin + "/signed-out");
  assert.deepEqual(url.searchParams.getAll("post_logout_redirect_uri"), [
    settings.origin + "/signed-out",
  ]);
});

test("providers without an end-session endpoint do not prevent local logout", () => {
  const config = new oidc.Configuration({
    issuer, authorization_endpoint: issuer + "/auth", token_endpoint: issuer + "/token",
  }, settings.clientId);
  assert.equal(providerLogoutUrl(config, settings), null);
});

function revocationConfig(revocationEndpoint: string | undefined,
  handler: (url: string, body: URLSearchParams) => Response) {
  const config = new oidc.Configuration({
    issuer, authorization_endpoint: issuer + "/protocol/openid-connect/auth",
    token_endpoint: issuer + "/protocol/openid-connect/token",
    ...(revocationEndpoint ? { revocation_endpoint: revocationEndpoint } : {}),
  }, settings.clientId, settings.clientSecret, oidc.ClientSecretPost(settings.clientSecret));
  config[oidc.customFetch] = async (url, options) => {
    return handler(String(url), new URLSearchParams(String(options.body)));
  };
  return config;
}

test("sign-out revokes the refresh token at the pinned issuer's revocation endpoint", async () => {
  const calls: { url: string; body: URLSearchParams }[] = [];
  const revoke = issuer + "/protocol/openid-connect/revoke";
  const config = revocationConfig(revoke, (url, body) => {
    calls.push({ url, body });
    return new Response(null, { status: 200 });
  });
  assert.equal(await revokeRefreshToken(config, settings, "offline-refresh-token"), "revoked");
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, revoke);
  assert.equal(calls[0].body.get("token"), "offline-refresh-token");
  assert.equal(calls[0].body.get("token_type_hint"), "refresh_token");
  assert.equal(calls[0].body.get("client_id"), settings.clientId);
});

test("refresh tokens are never sent to an off-issuer or missing revocation endpoint", async () => {
  for (const endpoint of [
    undefined, "https://evil.example/revoke", "http://idp.localhost:8443/realms/evidenceos-staging/r",
    "https://idp.localhost:8443/realms/other/protocol/openid-connect/revoke",
  ]) {
    let called = false;
    const config = revocationConfig(endpoint, () => {
      called = true;
      return new Response(null, { status: 200 });
    });
    assert.equal(await revokeRefreshToken(config, settings, "secret"), "unsupported");
    assert.equal(called, false, String(endpoint));
  }
});

test("revocation errors and hangs are bounded and reported, never thrown", async () => {
  const revoke = issuer + "/protocol/openid-connect/revoke";
  const failing = revocationConfig(revoke, () =>
    Response.json({ error: "server_error" }, { status: 500 }));
  assert.equal(await revokeRefreshToken(failing, settings, "t"), "failed");

  const hanging = new oidc.Configuration({
    issuer, token_endpoint: issuer + "/t", revocation_endpoint: revoke,
  }, settings.clientId, settings.clientSecret, oidc.ClientSecretPost(settings.clientSecret));
  hanging[oidc.customFetch] = () => new Promise<Response>(() => {});
  const started = Date.now();
  assert.equal(await revokeRefreshToken(hanging, settings, "t", 50), "failed");
  assert.ok(Date.now() - started < 1000);
});
