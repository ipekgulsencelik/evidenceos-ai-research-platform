/** OIDC provider configuration is pinned server-side; never derive endpoints
 * or the redirect origin from incoming Host / X-Forwarded-* request headers.
 */
import * as oidc from "openid-client";
import { type SessionLifetimes, sessionKeyConfigured, sessionLifetimes } from "./oidc-session";
import { sessionRegistryConfigured } from "./session-registry";
import { InvalidRefreshGrant, type RefreshedTokens } from "./session-tokens";

export interface BrowserOidcSettings {
  issuer: string;
  clientId: string;
  clientSecret: string;
  origin: string;
  callbackUrl: string;
  apiAudience: string;
  secureCookies: boolean;
  lifetimes: SessionLifetimes;
  /** Request `offline_access` so providers that require it issue a refresh token. */
  offlineAccess: boolean;
  /** Send prompt=consent with offline_access (OIDC Core 11). Requires offlineAccess. */
  offlineAccessPromptConsent: boolean;
}

function booleanSetting(raw: string | undefined): boolean | null {
  if (raw === undefined || raw === "" || raw === "false") return false;
  return raw === "true" ? true : null;
}

/** Scopes for the authorization request; never taken from a request parameter. */
export function authorizationScope(settings: Pick<BrowserOidcSettings, "offlineAccess">): string {
  return settings.offlineAccess ? "openid offline_access" : "openid";
}

/** Authorization-request parameters derived only from server configuration. */
export function authorizationParameters(
  settings: Pick<BrowserOidcSettings, "offlineAccess" | "offlineAccessPromptConsent">,
): { scope: string; prompt?: "consent" } {
  const scope = authorizationScope(settings);
  return settings.offlineAccess && settings.offlineAccessPromptConsent
    ? { scope, prompt: "consent" }
    : { scope };
}

export function browserOidcSettings(): BrowserOidcSettings | null {
  if (process.env.EVIDENCEOS_SECURITY_MODE !== "oidc") return null;
  const issuer = process.env.EVIDENCEOS_OIDC_ISSUER || "";
  const clientId = process.env.EVIDENCEOS_OIDC_WEB_CLIENT_ID || "";
  const clientSecret = process.env.EVIDENCEOS_OIDC_WEB_CLIENT_SECRET || "";
  const origin = process.env.EVIDENCEOS_WEB_ORIGIN || "";
  const apiAudience = process.env.EVIDENCEOS_OIDC_AUDIENCE || "";
  const lifetimes = sessionLifetimes();
  const offlineAccess = booleanSetting(process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS);
  const offlineAccessPromptConsent = booleanSetting(
    process.env.EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT,
  );
  // prompt=consent without offline_access is a configuration error, not a no-op.
  if (offlineAccessPromptConsent === null || (offlineAccessPromptConsent && !offlineAccess)) {
    return null;
  }

  if (!lifetimes || offlineAccess === null || !sessionKeyConfigured() || !sessionRegistryConfigured() || !issuer || clientId.length < 1 ||
      clientId.length > 256 || clientSecret.length < 20 ||
      clientSecret.length > 2048 || !apiAudience || apiAudience.length > 256 ||
      apiAudience === clientId) return null;
  try {
    const server = new URL(issuer);
    const browser = new URL(origin);
    const local = browser.hostname === "localhost" || browser.hostname === "127.0.0.1";
    const insecureLocal = browser.protocol === "http:" &&
      local && process.env.EVIDENCEOS_APP_ENV !== "production";
    if (server.protocol !== "https:" || server.username || server.password ||
        server.search || server.hash || issuer.length > 2048 ||
        !((browser.protocol === "https:") || insecureLocal) ||
        browser.username || browser.password || browser.pathname !== "/" ||
        browser.search || browser.hash || browser.origin !== origin) return null;

    return {
      issuer,
      clientId,
      clientSecret,
      origin,
      callbackUrl: origin + "/auth/callback",
      apiAudience,
      secureCookies: !insecureLocal,
      lifetimes,
      offlineAccess,
      offlineAccessPromptConsent,
    };
  } catch {
    return null;
  }
}

/** Per-request timeout for every identity-provider call made through the
 * discovered configuration (discovery, code exchange, refresh). openid-client
 * takes this value in SECONDS. It must stay well below the 15 s refresh lock
 * (`REFRESH_LOCK_MILLISECONDS`): one refresh is discovery plus one grant.
 */
export const OIDC_HTTP_TIMEOUT_SECONDS = 5;

export async function discoverProvider(settings: BrowserOidcSettings): Promise<oidc.Configuration> {
  // The provider SDK checks issuer identity and PKCE/ID token correctness.
  return oidc.discovery(
    new URL(settings.issuer),
    settings.clientId,
    settings.clientSecret,
    oidc.ClientSecretPost(settings.clientSecret),
    { timeout: OIDC_HTTP_TIMEOUT_SECONDS },
  );
}

function boundedToken(value: unknown): value is string {
  return typeof value === "string" && value.length >= 1 && value.length <= 8192;
}

/** Redeem a refresh token at the pinned provider. Never called from the browser. */
export async function refreshAccessToken(
  settings: BrowserOidcSettings,
  refreshToken: string,
): Promise<RefreshedTokens> {
  const config = await discoverProvider(settings);
  let tokens: Awaited<ReturnType<typeof oidc.refreshTokenGrant>>;
  try {
    tokens = await oidc.refreshTokenGrant(config, refreshToken);
  } catch (cause) {
    if (cause instanceof oidc.ResponseBodyError && cause.error === "invalid_grant") {
      throw new InvalidRefreshGrant("Refresh token rejected");
    }
    throw cause;
  }
  if (!boundedToken(tokens.access_token) || tokens.token_type?.toLowerCase() !== "bearer" ||
      typeof tokens.expires_in !== "number" || !Number.isFinite(tokens.expires_in) ||
      tokens.expires_in < 60 ||
      (tokens.refresh_token !== undefined && !boundedToken(tokens.refresh_token))) {
    throw new Error("Unusable token refresh response");
  }
  return {
    accessToken: tokens.access_token,
    expiresIn: Math.floor(tokens.expires_in),
    refreshToken: tokens.refresh_token,
  };
}
