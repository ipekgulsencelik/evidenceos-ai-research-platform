import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import test from "node:test";

import { createSessionId } from "./session-registry.ts";
import { fakeStorage, sessionRecord } from "./session-test-support.ts";
import {
  InvalidRefreshGrant, type RefreshedTokens, RefreshUnavailable, SessionExpired,
  type SessionTokenDependencies, activeAccessToken,
} from "./session-tokens.ts";

process.env.EVIDENCEOS_WEB_SESSION_KEY = randomBytes(32).toString("base64url");

const NOW = Math.floor(Date.now() / 1000);

function setup(overrides: Parameters<typeof sessionRecord>[0] = {}) {
  const storage = fakeStorage();
  const sid = createSessionId();
  const refreshCalls: string[] = [];
  let respond: (token: string) => Promise<RefreshedTokens> = async () => ({
    accessToken: "access-2", expiresIn: 300, refreshToken: "refresh-2",
  });
  const deps: SessionTokenDependencies = {
    registry: storage.registry,
    refresh: (token) => { refreshCalls.push(token); return respond(token); },
    idleSeconds: 1800,
    now: () => NOW,
    sleep: async () => { await new Promise((resolve) => setImmediate(resolve)); },
  };
  const record = sessionRecord({
    accessToken: "access-1", accessExpiresAt: NOW + 30, refreshToken: "refresh-1",
    expiresAt: NOW + 7200, ...overrides,
  });
  return {
    ...storage, sid, deps, refreshCalls, record,
    respondWith(fn: typeof respond) { respond = fn; },
    async start() { await storage.registry.register(sid, record, 600); },
  };
}

test("a fresh access token is returned without contacting the provider", async () => {
  const s = setup({ accessExpiresAt: NOW + 600 });
  await s.start();
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-1");
  assert.deepEqual(s.refreshCalls, []);
});

test("an expiring token is refreshed once; rotated tokens and idle TTL are stored", async () => {
  const s = setup();
  await s.start();
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-2");
  assert.deepEqual(s.refreshCalls, ["refresh-1"]);
  const stored = await s.registry.load(s.sid);
  assert.equal(stored?.refreshToken, "refresh-2");
  assert.equal(stored?.accessExpiresAt, NOW + 300);
  assert.equal(stored?.expiresAt, NOW + 7200, "refresh never extends the absolute expiry");
  assert.ok((s.ttl.get([...s.data.keys()].find((k) => k.includes(":session:v2:")) ?? "") ?? 0)
    <= 1800);
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-2");
  assert.equal(s.refreshCalls.length, 1);
});

test("providers that do not rotate keep the existing refresh token", async () => {
  const s = setup();
  s.respondWith(async () => ({ accessToken: "access-2", expiresIn: 300 }));
  await s.start();
  await activeAccessToken(s.sid, s.deps);
  assert.equal((await s.registry.load(s.sid))?.refreshToken, "refresh-1");
});

test("concurrent requests redeem a rotating refresh token exactly once", async () => {
  const s = setup();
  let release!: () => void;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  s.respondWith(async () => {
    await gate;
    return { accessToken: "access-2", expiresIn: 300, refreshToken: "refresh-2" };
  });
  await s.start();
  const requests = Array.from({ length: 5 }, () => activeAccessToken(s.sid, s.deps));
  await new Promise((resolve) => setImmediate(resolve));
  release();
  assert.deepEqual(await Promise.all(requests), Array(5).fill("access-2"));
  assert.deepEqual(s.refreshCalls, ["refresh-1"]);
});

test("invalid_grant ends the session centrally", async () => {
  const s = setup();
  s.respondWith(async () => { throw new InvalidRefreshGrant("revoked at IdP"); });
  await s.start();
  await assert.rejects(activeAccessToken(s.sid, s.deps), SessionExpired);
  assert.equal(await s.registry.isActive(s.sid), false);
  assert.equal(s.data.size, 0, "record and refresh lock are both gone");
});

test("provider outage keeps a still-valid token, then fails with 503 semantics", async () => {
  const s = setup();
  s.respondWith(async () => { throw new Error("ECONNREFUSED"); });
  await s.start();
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-1");
  assert.equal((await s.registry.load(s.sid))?.accessToken, "access-1", "nothing extended");

  const expired = setup({ accessExpiresAt: NOW - 1 });
  expired.respondWith(async () => { throw new Error("ECONNREFUSED"); });
  await expired.start();
  await assert.rejects(activeAccessToken(expired.sid, expired.deps), RefreshUnavailable);
  assert.equal(await expired.registry.isActive(expired.sid), true, "outage is not a logout");
});

test("without a refresh token the session ends when the access token expires", async () => {
  const s = setup({ refreshToken: undefined });
  await s.start();
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-1");
  const ended = setup({ refreshToken: undefined, accessExpiresAt: NOW - 1 });
  await ended.start();
  await assert.rejects(activeAccessToken(ended.sid, ended.deps), SessionExpired);
  assert.equal(await ended.registry.isActive(ended.sid), false);
  assert.deepEqual([...s.refreshCalls, ...ended.refreshCalls], []);
});

test("logout during an in-flight refresh is never undone", async () => {
  const s = setup();
  s.respondWith(async () => {
    await s.registry.revoke(s.sid); // user signs out while the IdP call is pending
    return { accessToken: "access-2", expiresIn: 300, refreshToken: "refresh-2" };
  });
  await s.start();
  await assert.rejects(activeAccessToken(s.sid, s.deps), SessionExpired);
  assert.equal(await s.registry.isActive(s.sid), false);
});

test("unknown or revoked sessions are rejected before any refresh", async () => {
  const s = setup();
  await assert.rejects(activeAccessToken(s.sid, s.deps), SessionExpired);
  assert.deepEqual(s.refreshCalls, []);
});

test("a stuck concurrent refresh falls back to a valid token, else 503", async () => {
  const s = setup();
  await s.start();
  assert.equal(await s.registry.acquireRefreshLock(s.sid), true); // held elsewhere
  assert.equal(await activeAccessToken(s.sid, s.deps), "access-1");

  const late = setup({ accessExpiresAt: NOW - 1 });
  await late.start();
  await late.registry.acquireRefreshLock(late.sid);
  await assert.rejects(activeAccessToken(late.sid, late.deps), RefreshUnavailable);
  assert.deepEqual([...s.refreshCalls, ...late.refreshCalls], []);
});
