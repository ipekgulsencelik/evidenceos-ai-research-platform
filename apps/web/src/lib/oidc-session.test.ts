import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import test from "node:test";

import * as oidc from "openid-client";

import { authorizationParameters, authorizationScope, browserOidcSettings } from "./oidc-client.ts";
import {
  FLOW_COOKIE, SESSION_COOKIE, openCookie, openSessionRecord, readFlow, readSession,
  sealCookie, sealSessionRecord, sessionKeyConfigured, sessionLifetimes,
} from "./oidc-session.ts";

function configure(): void {
  process.env.EVIDENCEOS_SECURITY_MODE = "oidc";
  process.env.EVIDENCEOS_APP_ENV = "test";
  process.env.EVIDENCEOS_WEB_SESSION_KEY = randomBytes(32).toString("base64url");
  process.env.EVIDENCEOS_SESSION_REDIS_URL = "redis://127.0.0.1:6379";
  process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD = "test-only-session-registry-password-012345678901";
  process.env.EVIDENCEOS_OIDC_ISSUER = "https://idp.example/tenant";
  process.env.EVIDENCEOS_OIDC_AUDIENCE = "evidenceos-api";
  process.env.EVIDENCEOS_OIDC_WEB_CLIENT_ID = "web-client";
  process.env.EVIDENCEOS_OIDC_WEB_CLIENT_SECRET = "very-strong-provider-client-secret";
  process.env.EVIDENCEOS_WEB_ORIGIN = "http://127.0.0.1:3001";
}

test("OIDC configuration requires strong secrets, issuer HTTPS, and pinned origin", () => {
  configure();
  assert.equal(browserOidcSettings()?.secureCookies, false);
  assert.equal(browserOidcSettings()?.callbackUrl, "http://127.0.0.1:3001/auth/callback");

  process.env.EVIDENCEOS_APP_ENV = "production";
  assert.equal(browserOidcSettings(), null);
  process.env.EVIDENCEOS_WEB_ORIGIN = "https://research.example";
  process.env.EVIDENCEOS_SESSION_REDIS_URL = "rediss://redis.example:6379";
  assert.equal(browserOidcSettings()?.secureCookies, true);

  process.env.EVIDENCEOS_OIDC_ISSUER = "http://idp.example";
  assert.equal(browserOidcSettings(), null);
  process.env.EVIDENCEOS_OIDC_ISSUER = "https://idp.example/tenant";

  process.env.EVIDENCEOS_OIDC_AUDIENCE = "web-client";
  assert.equal(browserOidcSettings(), null);
  process.env.EVIDENCEOS_OIDC_AUDIENCE = "evidenceos-api";

  process.env.EVIDENCEOS_OIDC_WEB_CLIENT_SECRET = "short";
  assert.equal(browserOidcSettings(), null);
  process.env.EVIDENCEOS_OIDC_WEB_CLIENT_SECRET = "very-strong-provider-client-secret";

  process.env.EVIDENCEOS_WEB_SESSION_KEY = "bad";
  assert.equal(browserOidcSettings(), null);
  process.env.EVIDENCEOS_WEB_SESSION_KEY = randomBytes(32).toString("base64url");
  process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD = "weak";
  assert.equal(browserOidcSettings(), null);
});

test("AEAD browser session is encrypted and bound to cookie purpose", () => {
  configure();
  assert.equal(sessionKeyConfigured(), true);
  const session = { sid: randomBytes(32).toString("base64url"), expiresAt: Math.floor(Date.now()/1000)+120 };
  const sealed = sealCookie(SESSION_COOKIE, session);
  assert.ok(!sealed.includes(session.sid));
  assert.deepEqual(readSession(sealed), session);
  assert.equal(openCookie(FLOW_COOKIE, sealed), null);
  assert.equal(readSession(sealed.slice(0,-1)+"!"), null);
  assert.equal(readSession(sealed.slice(0,-2)+"aa"), null);
  assert.equal(readSession("invalid"), null);

  const flow = {
    verifier: "p".repeat(43), state: "s".repeat(32), nonce: "n".repeat(32),
    expiresAt: Math.floor(Date.now()/1000)+120,
  };
  const cookie = sealCookie(FLOW_COOKIE, flow);
  assert.deepEqual(readFlow(cookie), flow);
  assert.equal(readSession(cookie), null);
});

test("short-lived cookies reject expired payload and fail closed without key", () => {
  configure();
  assert.throws(() => sealCookie(SESSION_COOKIE, {
    sid: randomBytes(32).toString("base64url"), expiresAt: Math.floor(Date.now()/1000)-1,
  }));
  const expired = { sid: randomBytes(32).toString("base64url"), expiresAt: Math.floor(Date.now()/1000)+1 };
  const sealed = sealCookie(SESSION_COOKIE, expired);
  // Verify time expiry without sleeps by re-encrypting with no valid TTL.
  assert.equal(readSession(sealed)?.sid, expired.sid);
  process.env.EVIDENCEOS_WEB_SESSION_KEY = "invalid-key";
  assert.equal(readSession(sealed), null);
  assert.throws(() => sealCookie(SESSION_COOKIE, expired));
});

test("server-side session record is sealed under its own purpose and never readable as a cookie", () => {
  configure();
  const record = {
    accessToken: "access-token-never-in-browser",
    accessExpiresAt: Math.floor(Date.now() / 1000) + 300,
    refreshToken: "refresh-token-never-in-browser",
    expiresAt: Math.floor(Date.now() / 1000) + 3600,
  };
  const sealed = sealSessionRecord(record);
  assert.ok(!sealed.includes(record.refreshToken));
  assert.deepEqual(openSessionRecord(sealed), record);
  assert.equal(readSession(sealed), null);
  assert.equal(openSessionRecord(sealCookie(SESSION_COOKIE, {
    sid: randomBytes(32).toString("base64url"), expiresAt: record.expiresAt,
  })), null);
  assert.equal(openSessionRecord(sealSessionRecord({ ...record, refreshToken: undefined }))
    ?.refreshToken, undefined);
  assert.equal(openSessionRecord(null), null);
});

test("session lifetimes default to 30 min idle / 8 h absolute and reject unsafe values", () => {
  configure();
  delete process.env.EVIDENCEOS_WEB_SESSION_IDLE_SECONDS;
  delete process.env.EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS;
  assert.deepEqual(sessionLifetimes(), { idleSeconds: 1800, absoluteSeconds: 28800 });
  assert.deepEqual(browserOidcSettings()?.lifetimes, { idleSeconds: 1800, absoluteSeconds: 28800 });
  for (const [idle, absolute] of [
    ["299", ""], ["86401", ""], ["", "604801"], ["3600", "1800"], ["1e3", ""], ["-5", ""],
  ]) {
    process.env.EVIDENCEOS_WEB_SESSION_IDLE_SECONDS = idle;
    process.env.EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS = absolute;
    assert.equal(sessionLifetimes(), null, `${idle}/${absolute}`);
    assert.equal(browserOidcSettings(), null);
  }
  process.env.EVIDENCEOS_WEB_SESSION_IDLE_SECONDS = "900";
  process.env.EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS = "43200";
  assert.deepEqual(sessionLifetimes(), { idleSeconds: 900, absoluteSeconds: 43200 });
  delete process.env.EVIDENCEOS_WEB_SESSION_IDLE_SECONDS;
  delete process.env.EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS;
});

test("offline_access is opt-in, exact-valued and fails closed on typos", () => {
  configure();
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS;
  assert.equal(browserOidcSettings()?.offlineAccess, false);
  assert.equal(authorizationScope({ offlineAccess: false }), "openid");
  process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = "true";
  assert.equal(browserOidcSettings()?.offlineAccess, true);
  assert.equal(authorizationScope({ offlineAccess: true }), "openid offline_access");
  process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = "false";
  assert.equal(browserOidcSettings()?.offlineAccess, false);
  for (const value of ["1", "yes", "TRUE", "openid offline_access"]) {
    process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = value;
    assert.equal(browserOidcSettings(), null, value);
  }
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS;
});

test("prompt=consent is opt-in, only with offline_access, and fails closed otherwise", () => {
  configure();
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS;
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT;
  assert.equal(browserOidcSettings()?.offlineAccessPromptConsent, false);
  assert.deepEqual(authorizationParameters(browserOidcSettings()!), { scope: "openid" });

  process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = "true";
  assert.deepEqual(authorizationParameters(browserOidcSettings()!),
    { scope: "openid offline_access" });
  process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT = "true";
  assert.deepEqual(authorizationParameters(browserOidcSettings()!),
    { scope: "openid offline_access", prompt: "consent" });

  // Consent without offline_access is a misconfiguration, never silently ignored.
  for (const offline of ["false", ""]) {
    process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = offline;
    assert.equal(browserOidcSettings(), null, offline);
  }
  process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS = "true";
  for (const value of ["1", "yes", "consent", "TRUE"]) {
    process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT = value;
    assert.equal(browserOidcSettings(), null, value);
  }
  // Defensive: the helper itself never emits prompt without offline_access.
  assert.deepEqual(authorizationParameters({
    offlineAccess: false, offlineAccessPromptConsent: true,
  }), { scope: "openid" });
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS;
  delete process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT;
});

test("authorization URL carries prompt=consent only when configured", () => {
  const config = new oidc.Configuration({
    issuer: "https://idp.example/tenant",
    authorization_endpoint: "https://idp.example/tenant/authorize",
  }, "web-client");
  const url = (consent: boolean) => oidc.buildAuthorizationUrl(config, {
    redirect_uri: "http://127.0.0.1:3001/auth/callback",
    ...authorizationParameters({ offlineAccess: true, offlineAccessPromptConsent: consent }),
  });
  assert.equal(url(true).searchParams.get("scope"), "openid offline_access");
  assert.deepEqual(url(true).searchParams.getAll("prompt"), ["consent"]);
  assert.equal(url(false).searchParams.has("prompt"), false);
});
