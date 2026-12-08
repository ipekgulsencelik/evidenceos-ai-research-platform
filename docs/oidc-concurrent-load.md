# Real OIDC concurrent quota load (disposable local staging only)

This opt-in scenario uses two genuine Keycloak browser sign-ins, Redis
session validation, Next.js BFF, FastAPI OIDC token validation, Redis API
quotas, and PostgreSQL project reads. It never writes project data or calls
academic/AI providers. No test credentials, project contents, principal
keys, screenshots, browser traces or tokens are printed as benchmark
metrics. Test failures can still include Playwright diagnostic context.
Only dedicated synthetic staging identities are permitted.

Use the prepared local staging stack and the locked Playwright version.
The separate overlay sets the per-principal quota to 24 requests/minute;
do not use the old six-request overlay simultaneously. Avoid other traffic
from either test account. Before starting ensure neither identity has used
the API in the preceding 60 seconds. Existing usage may reduce successful
responses, and a quota window expiring during login or measurement can
invalidate the scenario. The test requires at least one successful read
and eight quota rejections per burst; it deliberately does not assert
an exact successful count because login and initial page requests use
part of the quota.

From the repository root in PowerShell:

```powershell
docker compose --env-file .env.oidc-staging -f compose.oidc-staging.yaml -f compose.oidc-concurrent-load.yaml up -d --no-deps --force-recreate api
python scripts/check_oidc_staging.py
$env:EVIDENCEOS_E2E_CONCURRENT_LOAD = "1"
try {
    python scripts/run_local_oidc_rate_limit_e2e.py
} finally {
    Remove-Item Env:EVIDENCEOS_E2E_CONCURRENT_LOAD
    docker compose --env-file .env.oidc-staging -f compose.oidc-staging.yaml up -d --no-deps --force-recreate api
}
```

Each distinct identity performs four waves of eight parallel authenticated
GET requests. Each identity signs in immediately before its own burst, so
its fixed 60-second quota window opens just before it is measured and the
other identity's sign-in time cannot push a window boundary into a burst.
B signs in while A is saturated; B's identity read and a further read must
still succeed before B's own burst. All measured responses must be 200 or
429, with positive Retry-After at most 60 seconds on 429 and no-store.
The test confirms a local Redis session revocation for both accounts
on successful execution, and closes both browser contexts even on failure.
A failed test may leave a short-lived server-side session until expiry.
The successful logout checks do not navigate to the provider end-session
page and therefore do not demonstrate complete IdP logout.

The report emits counts, RPS and P50/P95/P99 for successes and quota
rejections separately. These are small sequential per-identity bursts,
not simultaneous multi-tenant throughput, production capacity, or
deployment stress evidence. Default CI validates JavaScript syntax and
Compose configuration only; real execution requires the operator's
disposable local Keycloak staging environment. No production credentials,
public endpoints, paid calls, or persistent volume deletion are needed.
