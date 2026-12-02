/** RP-Initiated Logout is offered only at the pinned OIDC issuer.
 * Never navigate the browser to arbitrary discovered origins, callback hosts,
 * or a URL provided by a request parameter.
 */
import * as oidc from "openid-client";

import type { BrowserOidcSettings } from "./oidc-client";

/** An HTTPS endpoint on the issuer's origin, under the issuer path. */
export function validatedIssuerEndpoint(issuer: string, endpoint: unknown): URL | null {
  if (typeof endpoint !== "string" || !endpoint || endpoint.length > 2048) return null;
  try {
    const issuerUrl = new URL(issuer);
    const target = new URL(endpoint);
    const prefix = issuerUrl.pathname.replace(/\/$/, "") + "/";
    if (issuerUrl.protocol !== "https:" || target.protocol !== "https:" ||
        target.origin !== issuerUrl.origin || !target.pathname.startsWith(prefix) ||
        target.username || target.password || target.search || target.hash) return null;
    return target;
  } catch {
    return null;
  }
}

export const validatedEndSessionEndpoint = validatedIssuerEndpoint;

export type RefreshTokenRevocation = "revoked" | "unsupported" | "failed";

/** Best-effort RFC 7009 revocation of the session's refresh token at sign-out.
 *
 * Offline tokens in particular can outlive the provider's browser session, so
 * they are revoked at the provider instead of only being forgotten locally.
 * The token is sent only to a revocation endpoint on the pinned issuer.
 */
export async function revokeRefreshToken(
  configuration: oidc.Configuration,
  settings: Pick<BrowserOidcSettings, "issuer">,
  refreshToken: string,
  timeoutMilliseconds = 3000,
): Promise<RefreshTokenRevocation> {
  const endpoint = validatedIssuerEndpoint(
    settings.issuer, configuration.serverMetadata().revocation_endpoint,
  );
  if (!endpoint) return "unsupported";
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    await Promise.race([
      oidc.tokenRevocation(configuration, refreshToken, { token_type_hint: "refresh_token" }),
      new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error("revocation timeout")), timeoutMilliseconds);
      }),
    ]);
    return "revoked";
  } catch {
    return "failed";
  } finally {
    if (timer) clearTimeout(timer);
  }
}

export function providerLogoutUrl(
  configuration: oidc.Configuration,
  settings: BrowserOidcSettings,
): string | null {
  const metadata = configuration.serverMetadata();
  const endpoint = validatedEndSessionEndpoint(settings.issuer, metadata.end_session_endpoint);
  if (!endpoint) return null;

  // Standard OIDC RP-Initiated Logout with client_id. Keycloak may request
  // explicit confirmation without id_token_hint; no ID token is exposed to JS.
  // The return page is fixed in server settings, never read from a request.
  // Keycloak must separately register this exact logout return URI.
  const postLogoutRedirect = settings.origin + "/signed-out";
  const url = oidc.buildEndSessionUrl(configuration, {
    post_logout_redirect_uri: postLogoutRedirect,
  });
  if (url.protocol !== "https:" || url.origin !== endpoint.origin ||
      url.pathname !== endpoint.pathname || url.username || url.password ||
      url.hash || url.searchParams.getAll("client_id").length !== 1 ||
      url.searchParams.get("client_id") !== settings.clientId ||
      url.searchParams.getAll("post_logout_redirect_uri").length !== 1 ||
      url.searchParams.get("post_logout_redirect_uri") !== postLogoutRedirect ||
      url.searchParams.has("id_token_hint")) return null;
  return url.toString();
}
