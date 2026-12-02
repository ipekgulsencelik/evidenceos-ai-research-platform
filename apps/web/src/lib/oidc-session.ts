/** Server-only, authenticated encryption for OIDC browser cookies and the
 * server-side session record.
 *
 * The browser cookie carries only a random session ID and the absolute session
 * expiry. Access and refresh tokens live in the Redis session record, which is
 * encrypted with the same server key under a different purpose (AAD), so a
 * copied encrypted cookie is denied immediately after central revocation and
 * no token ever reaches the browser.
 */
import { createCipheriv, createDecipheriv, randomBytes } from "node:crypto";

export const SESSION_COOKIE = "eos_session";
export const FLOW_COOKIE = "eos_oauth_flow";
export const SESSION_RECORD = "eos_session_record";
export const FLOW_MAX_SECONDS = 300;

/** Defaults: 30 minutes without a token refresh, 8 hours in total. */
export const DEFAULT_SESSION_IDLE_SECONDS = 1800;
export const DEFAULT_SESSION_ABSOLUTE_SECONDS = 28800;
const MIN_IDLE_SECONDS = 300;
const MAX_IDLE_SECONDS = 86400;
const MAX_ABSOLUTE_SECONDS = 604800;
/** Hard upper bound on any Redis session TTL, whatever the configuration. */
export const SESSION_MAX_SECONDS = MAX_ABSOLUTE_SECONDS;

export interface BrowserSession {
  sid: string;
  /** Absolute session end (Unix seconds). Never extended by refresh. */
  expiresAt: number;
}

export interface SessionRecord {
  accessToken: string;
  accessExpiresAt: number;
  refreshToken?: string;
  /** Absolute session end (Unix seconds); equal to the cookie's expiresAt. */
  expiresAt: number;
}

export interface OAuthFlow {
  verifier: string;
  state: string;
  nonce: string;
  expiresAt: number;
}

export interface SessionLifetimes {
  idleSeconds: number;
  absoluteSeconds: number;
}

function boundedInteger(raw: string | undefined, fallback: number, min: number, max: number):
  number | null {
  if (raw === undefined || raw === "") return fallback;
  if (!/^[0-9]{1,7}$/.test(raw)) return null;
  const value = Number(raw);
  return value >= min && value <= max ? value : null;
}

/** Validated session lifetimes; null (fail closed) for invalid configuration. */
export function sessionLifetimes(): SessionLifetimes | null {
  const idleSeconds = boundedInteger(
    process.env.EVIDENCEOS_WEB_SESSION_IDLE_SECONDS,
    DEFAULT_SESSION_IDLE_SECONDS, MIN_IDLE_SECONDS, MAX_IDLE_SECONDS,
  );
  const absoluteSeconds = boundedInteger(
    process.env.EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS,
    DEFAULT_SESSION_ABSOLUTE_SECONDS, MIN_IDLE_SECONDS, MAX_ABSOLUTE_SECONDS,
  );
  if (idleSeconds === null || absoluteSeconds === null || absoluteSeconds < idleSeconds) {
    return null;
  }
  return { idleSeconds, absoluteSeconds };
}

export function cookieOptions(secure: boolean, maxAge: number) {
  return {
    httpOnly: true as const,
    secure,
    sameSite: "lax" as const,
    path: "/",
    maxAge,
    priority: "high" as const,
  };
}

function key(): Buffer | null {
  const secret = process.env.EVIDENCEOS_WEB_SESSION_KEY;
  if (!secret || !/^[A-Za-z0-9_-]{43}$/.test(secret)) return null;
  const decoded = Buffer.from(secret, "base64url");
  return decoded.length === 32 ? decoded : null;
}

export function sessionKeyConfigured(): boolean {
  return key() !== null;
}

const COOKIE_JSON_LIMIT = 3000;
const COOKIE_DATA_LIMIT = 4096;
const RECORD_JSON_LIMIT = 24576;
const RECORD_DATA_LIMIT = 40000;

function seal(name: string, value: { expiresAt: number }, jsonLimit: number): string {
  const aesKey = key();
  if (!aesKey) throw new Error("OIDC session key is not configured");
  if (!Number.isSafeInteger(value.expiresAt) || value.expiresAt <= Date.now() / 1000) {
    throw new Error("Invalid session expiry");
  }
  const json = Buffer.from(JSON.stringify(value), "utf8");
  if (json.length > jsonLimit) throw new Error("OIDC sealed value exceeds safe length");
  const iv = randomBytes(12);
  const cipher = createCipheriv("aes-256-gcm", aesKey, iv);
  cipher.setAAD(Buffer.from("evidenceos:" + name + ":v1"));
  const encrypted = Buffer.concat([cipher.update(json), cipher.final()]);
  return Buffer.concat([iv, cipher.getAuthTag(), encrypted]).toString("base64url");
}

function open<T>(name: string, data: string | undefined, dataLimit: number): T | null {
  const aesKey = key();
  if (!aesKey || !data || data.length > dataLimit || !/^[A-Za-z0-9_-]+$/.test(data)) return null;
  try {
    const bytes = Buffer.from(data, "base64url");
    if (bytes.length < 29) return null;
    const decipher = createDecipheriv("aes-256-gcm", aesKey, bytes.subarray(0, 12));
    decipher.setAAD(Buffer.from("evidenceos:" + name + ":v1"));
    decipher.setAuthTag(bytes.subarray(12, 28));
    const value: unknown = JSON.parse(
      Buffer.concat([decipher.update(bytes.subarray(28)), decipher.final()]).toString("utf8"),
    );
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    const expiry = (value as Record<string, unknown>).expiresAt;
    if (typeof expiry !== "number" || !Number.isSafeInteger(expiry) ||
        expiry <= Math.floor(Date.now() / 1000)) return null;
    return value as T;
  } catch {
    return null;
  }
}

export function sealCookie(name: string, value: BrowserSession | OAuthFlow): string {
  return seal(name, value, COOKIE_JSON_LIMIT);
}

export function openCookie<T>(name: string, data: string | undefined): T | null {
  return open<T>(name, data, COOKIE_DATA_LIMIT);
}

export function sealSessionRecord(record: SessionRecord): string {
  return seal(SESSION_RECORD, record, RECORD_JSON_LIMIT);
}

function validToken(value: unknown): value is string {
  return typeof value === "string" && value.length >= 1 && value.length <= 8192;
}

export function openSessionRecord(data: string | null | undefined): SessionRecord | null {
  const record = open<SessionRecord>(SESSION_RECORD, data ?? undefined, RECORD_DATA_LIMIT);
  if (!record || !validToken(record.accessToken) ||
      !Number.isSafeInteger(record.accessExpiresAt) ||
      (record.refreshToken !== undefined && !validToken(record.refreshToken))) return null;
  return record;
}

export function readSession(value: string | undefined): BrowserSession | null {
  const session = openCookie<BrowserSession>(SESSION_COOKIE, value);
  if (!session || typeof session.sid !== "string" ||
      !/^[A-Za-z0-9_-]{43}$/.test(session.sid)) return null;
  return { sid: session.sid, expiresAt: session.expiresAt };
}

export function readFlow(value: string | undefined): OAuthFlow | null {
  const flow = openCookie<OAuthFlow>(FLOW_COOKIE, value);
  if (!flow || typeof flow.verifier !== "string" || typeof flow.state !== "string" ||
      typeof flow.nonce !== "string" || flow.verifier.length < 43 ||
      flow.state.length < 16 || flow.nonce.length < 16) return null;
  return flow;
}
