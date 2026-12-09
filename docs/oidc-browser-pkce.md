# OIDC browser login: Authorization Code + PKCE

This change connects EvidenceOS's Next.js backend-for-frontend (BFF) to the
cryptographic OIDC API verifier added in PR #18 and RBAC membership isolation
added in PR #17. It is an incremental integration, not a security certification.

## Setup

Use an OpenID Connect provider configured for a **confidential web client**
with Authorization Code flow and PKCE S256. Register the exact redirect URI:

`EVIDENCEOS_WEB_ORIGIN/auth/callback`

The frontend client ID is **not** the FastAPI resource audience. The provider
must issue **JWT access tokens** signed by the API's configured JWKS and carrying
the exact configured `EVIDENCEOS_OIDC_AUDIENCE`. Merely obtaining an ID token
for the web client is not sufficient.

Set the following in the root `.env` (never commit real values):

```dotenv
EVIDENCEOS_SECURITY_MODE=oidc
EVIDENCEOS_OIDC_ISSUER=https://your-provider.example/your-issuer
EVIDENCEOS_OIDC_JWKS_URL=https://your-provider.example/your-issuer/jwks
EVIDENCEOS_OIDC_AUDIENCE=evidenceos-api
EVIDENCEOS_OIDC_WEB_CLIENT_ID=your-web-client-id
EVIDENCEOS_OIDC_WEB_CLIENT_SECRET=your-confidential-web-client-secret
EVIDENCEOS_WEB_ORIGIN=http://127.0.0.1:3001
EVIDENCEOS_WEB_SESSION_KEY=generate-a-new-random-key
EVIDENCEOS_SESSION_REDIS_URL=redis://redis:6379
EVIDENCEOS_SESSION_REDIS_PASSWORD=a-unique-strong-32-plus-character-secret
```

Generate a new 32-byte random base64url key, for example:

```powershell
node -e "console.log(require('crypto').randomBytes(32).toString('base64url'))"
```

Use the printed value for `EVIDENCEOS_WEB_SESSION_KEY`. Generate an independent,
at-least-32-character Redis password. Redis is private to the Docker Compose
network and has no host port; this bundled Redis runs without persistence,
so a container restart safely invalidates all browser sessions. In production,
point `EVIDENCEOS_SESSION_REDIS_URL` to a managed `rediss://` TLS endpoint.
Any session key rotation invalidates all existing cookies. Never place the key in a GitHub issue,
screen recording or public deployment config.

Local `http://localhost` or `http://127.0.0.1` origins are permitted only
when `EVIDENCEOS_APP_ENV` is not `production`. Production configuration
requires HTTPS at a trusted external reverse proxy. The Docker Compose
ports remain bound to `127.0.0.1` by default.

Start:

```powershell
docker compose up --build -d
```

Then visit your exact `EVIDENCEOS_WEB_ORIGIN`; unauthenticated users are
redirected to `/signin`. Clicking **Sign in securely** initiates provider
authentication. `/auth/callback` exchanges the code, creates a server-encrypted
short-lived session, then redirects back to the workspace. Signing in again
from a browser that already has a session revokes the previous server-side
session record (best effort; a failed revoke never blocks the new sign-in),
so it does not linger until its idle timeout. The header contains
a POST-only **Sign out** action. Local and service-token modes remain intact.

## Security properties

- Maintained `openid-client` handles discovery, Authorization Code exchange,
  PKCE S256, authorization-response checks and ID token validation.
- A random `state`, `nonce` and code verifier are bound to the browser in a
  5-minute **encrypted HttpOnly, SameSite=Lax** transaction cookie.
- The ID token is never used as the API bearer token. Before creating a browser
  session, the BFF asks FastAPI to verify the **access token**, issuer,
  signature, expiry and API-specific audience. FastAPI continues verifying
  the token and project membership on every proxied request.
- The browser cookie (**AES-256-GCM encrypted, HttpOnly**) carries only a
  cryptographically random, 256-bit session ID and the absolute expiry. It
  contains **no access or refresh token**.
- Tokens are kept server-side in a Redis session record, itself sealed with
  AES-256-GCM under the Next.js server key (separate purpose/AAD from the
  cookie). The Redis key is a SHA-256 fingerprint of the session ID. No access
  or refresh token is returned to browser JavaScript or displayed in page HTML.
- Every workspace request and backend API call checks the centralized record;
  logout atomically deletes it, which also discards the refresh token. Redis
  outages deny access, not bypass revocation.

### Session lifetime and token refresh

- **Idle timeout** (`EVIDENCEOS_WEB_SESSION_IDLE_SECONDS`, default 1800,
  300–86400): every authenticated request slides the Redis TTL; a session
  with no requests for this long ends.
- **Absolute limit** (`EVIDENCEOS_WEB_SESSION_ABSOLUTE_SECONDS`, default 28800
  = 8 h, at least the idle timeout, max 604800): the session ends this long
  after sign-in regardless of activity. Refresh never extends it.
- When the stored access token is within 60 seconds of expiry, the BFF
  redeems the refresh token at the pinned provider (server-to-server, client
  secret authenticated). A Redis lock (15 s) ensures **one replica** redeems a
  given refresh token; concurrent requests wait for and reuse the result, so
  providers with refresh-token rotation and reuse detection are supported.
  The lock holds a random owner token and is released with an atomic
  compare-and-delete, so a holder whose lock already expired cannot release a
  lock another request has taken since. Every provider HTTP call (discovery,
  code exchange, refresh) times out after 5 seconds
  (`OIDC_HTTP_TIMEOUT_SECONDS`; `openid-client` reads this value in
  **seconds**), well inside the lock, and a test keeps it there.
  Rotated refresh tokens replace the stored one.
- `invalid_grant` (refresh token revoked, expired or reused at the IdP) ends
  the session centrally (401, sign in again). If the IdP is unreachable, a
  still-valid access token keeps being used; once it expires, API calls
  return 503 until the IdP is back. An outage is never treated as a logout
  and never extends any lifetime.
- Refreshed tokens are written with Redis `SET XX`, so a logout that happens
  while a refresh is in flight is never undone.
- If the provider issues **no refresh token** to the web client, the session
  ends 30 seconds before the access token expires, as before.

### `offline_access` (opt-in)

Some providers (for example Microsoft Entra ID and Auth0) only issue a refresh
token when the `offline_access` scope is requested. Set
`EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS=true` to request `openid offline_access`.
Only the exact values `true` and `false` (or unset, meaning `false`) are
accepted; anything else disables OIDC sign-in (503) rather than guessing.

Leave it unset for Keycloak: Keycloak already issues refresh tokens for
`openid`, and its `offline_access` tokens are **offline tokens** that survive
the Keycloak browser session and RP-Initiated Logout. The provider must also
allow the scope for the web client (and may show a consent screen). Per OIDC
Core §11, a provider may ignore `offline_access` unless the request also
carries `prompt=consent`. If your provider returns no refresh token with
`offline_access` alone (sessions then stay short, which is safe), also set
`EVIDENCEOS_OIDC_WEB_OFFLINE_ACCESS_PROMPT_CONSENT=true`.

- Exact `true`/`false` only (unset = `false`). Setting it to `true` while
  `offline_access` is off is treated as a misconfiguration: OIDC sign-in is
  disabled (503) instead of silently ignoring it.
- Trade-off: with `prompt=consent` the provider shows its consent screen on
  **every** sign-in (Entra ID and Auth0 do), not only the first. Enable it
  only if the provider otherwise withholds the refresh token.
- The parameters are built from server configuration only; a request can
  never add or remove `prompt` or scopes.

EvidenceOS idle and absolute limits apply either way: an offline refresh token
never keeps an EvidenceOS session alive beyond them.

### Sign-out

Logout deletes the server-side session record, including the refresh token,
then revokes that refresh token at the provider's RFC 7009 revocation
endpoint (server-to-server, client-authenticated, 3 s bound) before the
RP-Initiated Logout redirect. The token is sent only to a revocation endpoint
on the pinned issuer's origin and path. Revocation is best effort: providers
without a revocation endpoint (for example Entra ID) or a failed call do not
block logout, because the only copy of the token has already been deleted
and it never reached the browser.
- OIDC mode redirects unauthenticated HTML requests to login, returns 401
  for API requests, and rejects cross-origin state-changing API requests.
  Logout requires a same-origin POST with a non-safelisted header; exact `Origin` is checked when present, and missing `Origin` requires `Sec-Fetch-Site: same-origin`.
- All client-configured OIDC URLs and redirect origins are loaded from server
  environment variables, not request headers or query parameters.

## Limitations / mandatory follow-up

This milestone is **not sufficient for a general public internet launch**.
The browser session is **centrally revocable** through the Redis allowlist.
Local logout revokes all copies of that browser cookie after the Redis DELETE
succeeds. This does **not** revoke an independently stolen, raw JWT access
token against the FastAPI resource server; such a bearer token can remain
valid until its expiry or provider-side revocation. Also, already-in-flight
API requests may finish after logout. The app now requests RP-Initiated Logout when supported by the
configured provider. If discovery is unavailable, the local session remains
revoked while the user receives an explicit warning; IdP logout is not claimed.
A Keycloak confirmation screen may require user action. For higher assurance, add access-token introspection as
supported by the provider, device/session inventory, anomaly detection,
IdP-specific token lifecycle policy, replay protection for OAuth transaction
cookies, and automated real-provider integration tests. Deploy only with
TLS, trusted proxy configuration, external rate limiting, CSP/security headers,
observability, and a dedicated security review.

Old projects without mapped owners remain inaccessible to OIDC users. Use a
separate explicitly authorized migration to allocate ownership; never assign
all projects automatically to the first account.

The web is a BFF, **not** a new identity provider. OIDC users cannot use
the old static service token as a shortcut. Existing local and service-token
modes continue only for the previous localhost single-operator workflow.

## Browser sign-out request and CSRF protection

The Sign out button submits an authenticated **same-origin fetch POST** to
`/auth/logout`. It sends the non-CORS-safelisted
`X-EvidenceOS-Logout: 1` header. The server revokes the Redis session
**before** fetching OIDC discovery and then returns a no-store JSON payload
with a trusted next navigation target. JavaScript navigates top-level
to the provider's discovered `end_session_endpoint` using the
`openid-client` RP-Initiated Logout helper. It never fetches that endpoint
inside JavaScript, because cross-origin Fetch/CORS is not a logout mechanism. The server validates the exact pinned
`EVIDENCEOS_WEB_ORIGIN` when the browser supplies `Origin`; if a browser
omits that header, it accepts the request only with the same-origin
`Sec-Fetch-Site` browser-generated metadata **and** the explicit custom
header. Cross-origin, `Origin: null`, untrusted origins, and bare form
POSTs are rejected. Plain GET navigation to `/auth/logout` is never a
valid logout action. Do not weaken this to accept arbitrary `Referer`,
`Host`, or `X-Forwarded-Host` values.

If Redis is unavailable, the server returns 503 **without clearing session
cookies** and the UI does not pretend revocation succeeded. If the provider
is unavailable or publishes no trusted end-session endpoint, the browser
returns to `/signin?notice=provider-logout-unavailable`: the application
session is revoked, while the Keycloak/IdP SSO session may still be active.

The RP-Initiated Logout request binds the confidential `client_id` and a
**fixed**, server-derived `post_logout_redirect_uri` to
`EVIDENCEOS_WEB_ORIGIN/signed-out`. This URI must be registered as an exact
**Valid Post Logout Redirect URI** in the IdP client. No user-controlled URL,
ID token hint, access token, or client secret is placed in the navigation URL.
Keycloak 26 may show a logout-confirmation page and a return-to-application
link depending on the client's confirmation settings; do not bypass this.
Upon returning to `/signed-out`, EvidenceOS shows **You are logged out**
and an explicit **Sign in again** link to `/auth/login`; it never starts a
new login without the user clicking that link.

For a previously provisioned local test realm, run
`python scripts/configure_oidc_staging_logout.py` once after updating
the code. This securely changes only the existing web client's logout
allowlist entry and preserves accounts, research projects, and keys. New
staging realm imports register the address from the outset.

Logout does not revoke independently stolen raw JWT bearer tokens, already
in-flight API requests or every unrelated device/SSO session. Verify the
effect against the chosen provider and its session policies.
