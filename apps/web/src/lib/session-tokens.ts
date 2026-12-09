/** Server-side access-token lifecycle for a browser session (BFF pattern).
 *
 * The browser only holds a session ID. When the stored access token is within
 * REFRESH_SKEW_SECONDS of expiry, exactly one replica (Redis lock) redeems the
 * refresh token and stores the new tokens; other concurrent requests wait for
 * that result instead of redeeming a rotating refresh token a second time.
 * The absolute session expiry is never extended by a refresh.
 */
import type { RedisSessionRegistry } from "./session-registry";
import { sessionTtl } from "./session-registry";
import type { SessionRecord } from "./oidc-session";

export const REFRESH_SKEW_SECONDS = 60;
const WAIT_STEP_MILLISECONDS = 150;
const WAIT_STEPS = 40;

export interface RefreshedTokens {
  accessToken: string;
  expiresIn: number;
  refreshToken?: string;
}

/** The session cannot continue: the caller must sign in again (HTTP 401). */
export class SessionExpired extends Error {}
/** Tokens could not be refreshed right now; retry later (HTTP 503). */
export class RefreshUnavailable extends Error {}
/** The identity provider rejected the refresh token (OAuth invalid_grant). */
export class InvalidRefreshGrant extends Error {}

export interface SessionTokenDependencies {
  registry: Pick<RedisSessionRegistry,
    "load" | "replace" | "revoke" | "acquireRefreshLock" | "releaseRefreshLock">;
  refresh: (refreshToken: string) => Promise<RefreshedTokens>;
  idleSeconds: number;
  now?: () => number;
  sleep?: (milliseconds: number) => Promise<void>;
}

function fresh(record: SessionRecord, now: number): boolean {
  return record.accessExpiresAt - now > REFRESH_SKEW_SECONDS;
}

/** Return a usable access token for the session, refreshing it if needed. */
export async function activeAccessToken(
  sessionId: string,
  deps: SessionTokenDependencies,
): Promise<string> {
  const now = deps.now ?? (() => Math.floor(Date.now() / 1000));
  const sleep = deps.sleep ?? ((ms: number) => new Promise<void>((r) => setTimeout(r, ms)));
  const { registry } = deps;

  const initial = await registry.load(sessionId);
  if (!initial) throw new SessionExpired("No active session");
  if (fresh(initial, now())) return initial.accessToken;
  if (!initial.refreshToken) {
    if (initial.accessExpiresAt > now()) return initial.accessToken;
    await registry.revoke(sessionId);
    throw new SessionExpired("Access token expired and no refresh token is available");
  }

  const lockOwner = await registry.acquireRefreshLock(sessionId);
  if (lockOwner === null) {
    // Another request or replica is refreshing: wait for its result.
    for (let step = 0; step < WAIT_STEPS; step += 1) {
      await sleep(WAIT_STEP_MILLISECONDS);
      const current = await registry.load(sessionId);
      if (!current) throw new SessionExpired("Session ended during refresh");
      if (fresh(current, now())) return current.accessToken;
    }
    if (initial.accessExpiresAt > now()) return initial.accessToken;
    throw new RefreshUnavailable("Concurrent session refresh did not complete");
  }

  try {
    // Re-read under the lock: a refresh may have completed meanwhile.
    const record = await registry.load(sessionId);
    if (!record) throw new SessionExpired("Session ended before refresh");
    if (fresh(record, now())) return record.accessToken;
    if (!record.refreshToken) throw new SessionExpired("Refresh token is no longer available");

    let tokens: RefreshedTokens;
    try {
      tokens = await deps.refresh(record.refreshToken);
    } catch (cause) {
      if (cause instanceof InvalidRefreshGrant) {
        // Revoked, expired or reused at the provider: end the session centrally.
        await registry.revoke(sessionId);
        throw new SessionExpired("Identity provider rejected the refresh token");
      }
      // Provider unreachable: keep serving a still-valid token; never extend it.
      if (record.accessExpiresAt > now()) return record.accessToken;
      throw new RefreshUnavailable("Identity provider is unavailable for token refresh");
    }

    const issuedAt = now();
    const next: SessionRecord = {
      accessToken: tokens.accessToken,
      accessExpiresAt: issuedAt + tokens.expiresIn,
      // Providers that rotate refresh tokens return a new one; others reuse it.
      refreshToken: tokens.refreshToken ?? record.refreshToken,
      expiresAt: record.expiresAt,
    };
    const ttl = sessionTtl(next, deps.idleSeconds, issuedAt);
    if (ttl < 1 || !(await registry.replace(sessionId, next, ttl))) {
      // Absolute expiry reached, or the session was revoked while refreshing.
      throw new SessionExpired("Session ended during refresh");
    }
    return next.accessToken;
  } finally {
    await registry.releaseRefreshLock(sessionId, lockOwner).catch(() => undefined);
  }
}
