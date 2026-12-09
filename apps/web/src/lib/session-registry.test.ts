import assert from "node:assert/strict";
import test from "node:test";

import { randomBytes } from "node:crypto";

import { fakeStorage, sessionRecord } from "./session-test-support.ts";
import {
  createSessionId, RedisSessionRegistry, sessionReconnectDelay, sessionReconnectStrategy,
  sessionRefreshLockKey, sessionRegistryConfigured, sessionRegistryKey, sessionTtl,
  startBrowserSession,
} from "./session-registry.ts";

type Store = ConstructorParameters<typeof RedisSessionRegistry>[0];

function configureKey(): void {
  process.env.EVIDENCEOS_WEB_SESSION_KEY = randomBytes(32).toString("base64url");
}

test("session identifiers are random and Redis keys never expose them", () => {
  const first = createSessionId();
  const second = createSessionId();
  assert.notEqual(first, second);
  assert.match(first, /^[A-Za-z0-9_-]{43}$/);
  assert.match(sessionRegistryKey(first), /^evidenceos:session:v2:[a-f0-9]{64}$/);
  assert.ok(!sessionRegistryKey(first).includes(first));
  assert.ok(!sessionRefreshLockKey(first).includes(first));
  assert.notEqual(sessionRefreshLockKey(first), sessionRegistryKey(first));
  assert.throws(() => sessionRegistryKey("not-a-session"), /Invalid session ID/);
});

test("registration is single-use, tokens are encrypted at rest, revocation is central", async () => {
  configureKey();
  const { data, registry } = fakeStorage();
  const sid = createSessionId();
  const record = sessionRecord();
  assert.equal(await registry.isActive(sid), false);
  await registry.register(sid, record, 120);
  assert.equal(await registry.isActive(sid), true);
  assert.deepEqual(await registry.load(sid), record);
  const stored = data.get(sessionRegistryKey(sid)) ?? "";
  assert.ok(!stored.includes(record.accessToken) && !stored.includes(record.refreshToken ?? ""));
  await assert.rejects(registry.register(sid, record, 120), /collision/);
  assert.ok(await registry.acquireRefreshLock(sid));
  await registry.revoke(sid);
  assert.equal(await registry.isActive(sid), false);
  assert.equal(data.size, 0, "revocation also drops the refresh lock");
  await registry.revoke(sid); // idempotent
  assert.equal(await registry.isActive(sid), false);
});

test("replace never resurrects a revoked session", async () => {
  configureKey();
  const { registry } = fakeStorage();
  const sid = createSessionId();
  assert.equal(await registry.replace(sid, sessionRecord(), 60), false);
  await registry.register(sid, sessionRecord(), 60);
  const updated = sessionRecord({ accessToken: "rotated-access-token" });
  assert.equal(await registry.replace(sid, updated, 60), true);
  assert.equal((await registry.load(sid))?.accessToken, "rotated-access-token");
  await registry.revoke(sid);
  assert.equal(await registry.replace(sid, updated, 60), false);
  assert.equal(await registry.isActive(sid), false);
});

test("activity slides the idle timeout but never past the absolute expiry", async () => {
  configureKey();
  const { registry, ttl } = fakeStorage();
  const now = Math.floor(Date.now() / 1000);
  const sid = createSessionId();
  await registry.register(sid, sessionRecord({ expiresAt: now + 7200 }), 60);
  assert.equal(await registry.touch(sid, 1800), true);
  assert.equal(ttl.get(sessionRegistryKey(sid)), 1800);

  const ending = createSessionId();
  await registry.register(ending, sessionRecord({ expiresAt: now + 100 }), 60);
  assert.equal(await registry.touch(ending, 1800), true);
  assert.ok((ttl.get(sessionRegistryKey(ending)) ?? 0) <= 100);
  assert.equal(await registry.touch(createSessionId(), 1800), false);

  assert.equal(sessionTtl({ expiresAt: now + 50 }, 1800, now), 50);
  assert.equal(sessionTtl({ expiresAt: now + 9000 }, 1800, now), 1800);
});

test("only one refresh lock holder at a time", async () => {
  const { registry } = fakeStorage();
  const sid = createSessionId();
  const owner = await registry.acquireRefreshLock(sid);
  assert.match(owner ?? "", /^[a-f0-9]{32}$/);
  assert.equal(await registry.acquireRefreshLock(sid), null);
  await registry.releaseRefreshLock(sid, owner!);
  assert.ok(await registry.acquireRefreshLock(sid));
});

test("a holder whose lock expired cannot release a lock acquired since", async () => {
  const { data, registry } = fakeStorage();
  const sid = createSessionId();
  const stale = await registry.acquireRefreshLock(sid);
  data.delete(sessionRefreshLockKey(sid)); // the 15 s PX expiry elapses
  const current = await registry.acquireRefreshLock(sid);
  assert.ok(stale && current && stale !== current);
  await registry.releaseRefreshLock(sid, stale); // the slow holder's finally block
  assert.equal(data.get(sessionRefreshLockKey(sid)), current, "newer lock survives");
  assert.equal(await registry.acquireRefreshLock(sid), null, "no third refresher");
  await registry.releaseRefreshLock(sid, current);
  assert.equal(data.has(sessionRefreshLockKey(sid)), false);
});

test("signing in again revokes the browser's previous server session", async () => {
  configureKey();
  const { registry } = fakeStorage();
  const first = await startBrowserSession(registry, sessionRecord(), 120);
  assert.equal(await registry.isActive(first), true);
  const second = await startBrowserSession(registry, sessionRecord(), 120, first);
  assert.notEqual(second, first);
  assert.equal(await registry.isActive(second), true);
  assert.equal(await registry.isActive(first), false, "a copied old cookie stops working");

  // Revocation is best effort and only after the new record exists.
  const failing = {
    register: registry.register.bind(registry),
    revoke: async () => { throw new Error("redis hiccup"); },
  };
  const third = await startBrowserSession(failing, sessionRecord(), 120, second);
  assert.equal(await registry.isActive(third), true);
});

test("invalid TTL, corrupt records and storage outages never allow a session", async () => {
  configureKey();
  const sid = createSessionId();
  const { data, registry } = fakeStorage();
  await assert.rejects(registry.register(sid, sessionRecord(), 0), /Invalid session TTL/);
  await assert.rejects(registry.register(sid, sessionRecord(), 604801), /Invalid session TTL/);
  await assert.rejects(registry.register(sid, sessionRecord(), 1.2), /Invalid session TTL/);
  data.set(sessionRegistryKey(sid), "1"); // legacy v1-style or tampered value
  assert.equal(await registry.isActive(sid), false);
  const offline = async () => { throw new Error("redis offline"); };
  const unavailable = new RedisSessionRegistry({
    get: offline, set: offline, del: offline, expire: offline,
  } as unknown as Store);
  await assert.rejects(unavailable.isActive(sid), /redis offline/);
  await assert.rejects(unavailable.register(sid, sessionRecord(), 100), /redis offline/);
  await assert.rejects(unavailable.revoke(sid), /redis offline/);
  await assert.rejects(unavailable.touch(sid, 100), /redis offline/);
});

test("OIDC store requires strong password and secure production transport", () => {
  const oldUrl = process.env.EVIDENCEOS_SESSION_REDIS_URL;
  const oldPassword = process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD;
  const oldEnv = process.env.EVIDENCEOS_APP_ENV;
  try {
    process.env.EVIDENCEOS_APP_ENV = "development";
    process.env.EVIDENCEOS_SESSION_REDIS_URL = "redis://redis:6379";
    process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD = "strong-local-redis-password-0123456789";
    assert.equal(sessionRegistryConfigured(), true);
    process.env.EVIDENCEOS_APP_ENV = "production";
    assert.equal(sessionRegistryConfigured(), false);
    process.env.EVIDENCEOS_SESSION_REDIS_URL = "rediss://redis.example:6379";
    assert.equal(sessionRegistryConfigured(), true);
    process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD = "weak";
    assert.equal(sessionRegistryConfigured(), false);
  } finally {
    if (oldUrl === undefined) delete process.env.EVIDENCEOS_SESSION_REDIS_URL;
    else process.env.EVIDENCEOS_SESSION_REDIS_URL = oldUrl;
    if (oldPassword === undefined) delete process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD;
    else process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD = oldPassword;
    if (oldEnv === undefined) delete process.env.EVIDENCEOS_APP_ENV;
    else process.env.EVIDENCEOS_APP_ENV = oldEnv;
  }
});

test("reconnect delay never abandons recovery, even after long Redis outages", () => {
  assert.equal(sessionReconnectDelay(0), 250);
  assert.equal(sessionReconnectDelay(1), 500);
  assert.equal(sessionReconnectDelay(2), 1000);
  assert.equal(sessionReconnectDelay(3), 2000);
  assert.equal(sessionReconnectDelay(4), 4000);
  assert.equal(sessionReconnectDelay(5), 8000);
  assert.equal(sessionReconnectDelay(1000), 8000);
  assert.equal(typeof sessionReconnectDelay(1000), "number");
});

test("initial Redis connection fails promptly, but established sessions keep retrying", () => {
  assert.equal(sessionReconnectStrategy(0, false), 250);
  assert.equal(sessionReconnectStrategy(2, false), 1000);
  assert.ok(sessionReconnectStrategy(3, false) instanceof Error);
  assert.ok(sessionReconnectStrategy(100, false) instanceof Error);
  assert.equal(sessionReconnectStrategy(3, true), 2000);
  assert.equal(sessionReconnectStrategy(100, true), 8000);
});
