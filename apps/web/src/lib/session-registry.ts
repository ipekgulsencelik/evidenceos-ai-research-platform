/** Centralized OIDC server-side session store, backed by Redis with bounded TTL.
 *
 * The encrypted HttpOnly browser cookie carries a random session identifier.
 * The Redis record (AES-256-GCM sealed) holds the access token, the optional
 * refresh token and the session expiry. Authorization requires a live record;
 * logout deletes it atomically across Next.js replicas, which also discards
 * the refresh token. Missing Redis never grants access.
 */
import { createHash, randomBytes } from "node:crypto";
import { createClient } from "redis";

import {
  SESSION_MAX_SECONDS, type SessionRecord, openSessionRecord, sealSessionRecord,
} from "./oidc-session";

type SessionRedisCommands = Pick<
  ReturnType<typeof createClient>, "set" | "get" | "del" | "expire" | "eval"
>;

const SESSION_ID_PATTERN = /^[A-Za-z0-9_-]{43}$/;
const SESSION_NAMESPACE = "evidenceos:session:v2:";
const LOCK_NAMESPACE = "evidenceos:session-refresh-lock:v1:";
/** Longer than one refresh (discovery + grant, each bounded by
 * OIDC_HTTP_TIMEOUT_SECONDS), so a lock normally outlives its holder's work. */
export const REFRESH_LOCK_MILLISECONDS = 15000;

/** Delete the lock only if it still holds this holder's token. */
const RELEASE_LOCK_SCRIPT =
  "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) end return 0";

export function createSessionId(): string {
  return randomBytes(32).toString("base64url");
}

function fingerprint(sessionId: string): string {
  if (!SESSION_ID_PATTERN.test(sessionId)) throw new Error("Invalid session ID");
  // Never persist or log the session bearer identifier as a Redis key.
  return createHash("sha256").update(sessionId).digest("hex");
}

export function sessionRegistryKey(sessionId: string): string {
  return SESSION_NAMESPACE + fingerprint(sessionId);
}

export function sessionRefreshLockKey(sessionId: string): string {
  return LOCK_NAMESPACE + fingerprint(sessionId);
}

function validTtl(ttlSeconds: number): void {
  if (!Number.isInteger(ttlSeconds) || ttlSeconds < 1 || ttlSeconds > SESSION_MAX_SECONDS) {
    throw new Error("Invalid session TTL");
  }
}

/** Seconds a record may live: the idle timeout, capped by the absolute expiry. */
export function sessionTtl(
  record: Pick<SessionRecord, "expiresAt">, idleSeconds: number,
  nowSeconds: number = Math.floor(Date.now() / 1000),
): number {
  return Math.min(idleSeconds, record.expiresAt - nowSeconds, SESSION_MAX_SECONDS);
}

export class RedisSessionRegistry {
  constructor(private readonly redis: SessionRedisCommands) {}

  async register(sessionId: string, record: SessionRecord, ttlSeconds: number): Promise<void> {
    validTtl(ttlSeconds);
    // NX prevents accidental replacement if a random ID somehow collided.
    const result = await this.redis.set(sessionRegistryKey(sessionId), sealSessionRecord(record), {
      EX: ttlSeconds, NX: true,
    });
    if (result !== "OK") throw new Error("Session ID collision");
  }

  /** Store refreshed tokens. XX: a session revoked meanwhile is never resurrected. */
  async replace(sessionId: string, record: SessionRecord, ttlSeconds: number): Promise<boolean> {
    validTtl(ttlSeconds);
    const result = await this.redis.set(sessionRegistryKey(sessionId), sealSessionRecord(record), {
      EX: ttlSeconds, XX: true,
    });
    return result === "OK";
  }

  async load(sessionId: string): Promise<SessionRecord | null> {
    const value = await this.redis.get(sessionRegistryKey(sessionId));
    return typeof value === "string" ? openSessionRecord(value) : null;
  }

  async isActive(sessionId: string): Promise<boolean> {
    return (await this.load(sessionId)) !== null;
  }

  /** Record activity: slide the idle timeout, never past the absolute expiry. */
  async touch(sessionId: string, idleSeconds: number): Promise<boolean> {
    const record = await this.load(sessionId);
    if (!record) return false;
    const ttl = sessionTtl(record, idleSeconds);
    if (ttl < 1) return false;
    await this.redis.expire(sessionRegistryKey(sessionId), ttl);
    return true;
  }

  async revoke(sessionId: string): Promise<void> {
    // Deletion takes effect for every replica. A missing record is idempotent.
    await this.redis.del([sessionRegistryKey(sessionId), sessionRefreshLockKey(sessionId)]);
  }

  /** One replica refreshes a session at a time, so a rotating refresh token is used once.
   * Returns an ownership token for releaseRefreshLock, or null if the lock is held. */
  async acquireRefreshLock(sessionId: string): Promise<string | null> {
    const owner = randomBytes(16).toString("hex");
    const result = await this.redis.set(sessionRefreshLockKey(sessionId), owner, {
      PX: REFRESH_LOCK_MILLISECONDS, NX: true,
    });
    return result === "OK" ? owner : null;
  }

  /** Atomically release the lock only if it is still ours: a holder whose lock
   * expired must not delete a lock that another request has since acquired. */
  async releaseRefreshLock(sessionId: string, owner: string): Promise<void> {
    await this.redis.eval(RELEASE_LOCK_SCRIPT, {
      keys: [sessionRefreshLockKey(sessionId)], arguments: [owner],
    });
  }
}

/** Register a new browser session and revoke the one it replaces, if any.
 *
 * Signing in again from a browser that still carries a session cookie must
 * not leave the old server record valid until its idle expiry: a copied old
 * cookie would keep working. Revocation is best effort and happens only after
 * the new record exists, so a Redis hiccup never blocks a successful login.
 */
export async function startBrowserSession(
  registry: Pick<RedisSessionRegistry, "register" | "revoke">,
  record: SessionRecord,
  ttlSeconds: number,
  previousSessionId?: string,
): Promise<string> {
  const sessionId = createSessionId();
  await registry.register(sessionId, record, ttlSeconds);
  if (previousSessionId && previousSessionId !== sessionId) {
    await registry.revoke(previousSessionId).catch(() => undefined);
  }
  return sessionId;
}

/** Reject insecure/missing Redis configuration before starting OIDC login. */
export function sessionRegistryConfigured(): boolean {
  const url = process.env.EVIDENCEOS_SESSION_REDIS_URL || "";
  const password = process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD || "";
  if (password.length < 32 || password.length > 512) return false;
  try {
    const parsed = new URL(url);
    return ["redis:", "rediss:"].includes(parsed.protocol) &&
      Boolean(parsed.hostname) && !parsed.username && !parsed.password &&
      !parsed.search && !parsed.hash && ["", "/"].includes(parsed.pathname) &&
      url.length <= 2048 &&
      !(process.env.EVIDENCEOS_APP_ENV === "production" && parsed.protocol !== "rediss:");
  } catch {
    return false;
  }
}

/** Keep retrying with a bounded delay. With disableOfflineQueue enabled,
 * individual authorization commands fail closed while Redis is offline,
 * but an eventually recovered service reconnects without a process restart.
 */
export function sessionReconnectDelay(retries: number): number {
  return Math.min(250 * 2 ** Math.min(Math.max(retries, 0), 5), 8000);
}

/** Bound the *initial* connection attempt, or an unconfigured/unreachable
 * Redis would hang login instead of returning 503. After any successful
 * connection, keep reconnecting indefinitely while each request fails closed.
 */
export function sessionReconnectStrategy(retries: number, connectedOnce: boolean): number | Error {
  if (!connectedOnce && retries >= 3) {
    return new Error("Initial session store connection is unavailable");
  }
  return sessionReconnectDelay(retries);
}

let registryPromise: Promise<RedisSessionRegistry> | undefined;
// Only the connection state is read from the cached client; the registry
// itself goes through SessionRedisCommands.
let registryClient: Pick<ReturnType<typeof createClient>, "isOpen"> | undefined;

/** Reuse the connection across requests; missing/failed storage fails closed. */
export async function getSessionRegistry(): Promise<RedisSessionRegistry> {
  const url = process.env.EVIDENCEOS_SESSION_REDIS_URL || "";
  const password = process.env.EVIDENCEOS_SESSION_REDIS_PASSWORD || "";
  if (process.env.EVIDENCEOS_SECURITY_MODE !== "oidc" || !sessionRegistryConfigured()) {
    throw new Error("Central OIDC session registry is not configured");
  }

  // A socket which was explicitly/permanently closed cannot reconnect.
  // Drop the cached instance so the next request can establish a new one.
  if (registryClient && !registryClient.isOpen) {
    registryPromise = undefined;
    registryClient = undefined;
  }
  if (!registryPromise) {
    registryPromise = (async () => {
      let connectedOnce = false;
      const client = createClient({
        url,
        password,
        disableOfflineQueue: true,
        socket: {
          connectTimeout: 1500,
          reconnectStrategy: (retries: number) =>
            sessionReconnectStrategy(retries, connectedOnce),
        },
      });
      // Redis requires an error listener; requests surface operation errors.
      client.on("error", () => {});
      client.on("ready", () => { connectedOnce = true; });
      await client.connect();
      registryClient = client;
      return new RedisSessionRegistry(client);
    })().catch((cause: unknown) => {
      registryPromise = undefined;
      registryClient = undefined;
      throw cause;
    });
  }
  return registryPromise;
}
