# EvidenceOS verification record

## Verified main baseline — 2026-12-16

Source commit: `88c168752a4e4c3ae6b341fdb95492053531c396`.
[CI run 49839668230](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/49839668230) passed all four jobs (quality, postgres-integration, web, docker).

- Backend: 385 passed, 16 skipped, 1 warning (a deliberately short HMAC key in an OIDC rejection test); branch-inclusive coverage 91.95% (minimum 80%). Ruff lint and format and strict mypy 2.4.1 (147 source files) passed. The separate Redis rate-limit integration and synthetic load and resilience runs passed.
- PostgreSQL integration: 14 passed; Alembic migrations through 0008 succeeded.
- Web: 152 unit tests and 2 separate Redis session integration tests passed, production build succeeded and the citation-library browser test passed. npm audit reported zero vulnerabilities for this run.
- Docker job passed, including image builds, the API runtime-user write check, loopback ingress checks and synthetic recovery, alerting and release checks.
- Covers the review fixes and dependency upgrades merged since December 2: pypdf 7, redis-py 8, node-redis 6 (RESP3), mypy 2, lucide-react 1, the httpx2 test client and Keycloak 26.8.3 for local staging.
- Real OIDC provider acceptance of the changed session handling (sign-in timeout, refresh lock, previous-session revocation) is still unverified; the separate `oidc-provider-e2e` workflow was not run.

## Verified main baseline — 2026-12-02 (journal preview)

Source commit: `9325ce9d3f161993dc67535169b837443d54504a`.
[CI run 46851831479](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/46851831479) passed all four jobs.

- Backend: 241 passed, 7 skipped, 2 warnings; branch-inclusive coverage 92.52%.
- Redis integration: 1 passed; PostgreSQL integration: 6 passed.
- Web: 108 unit tests and 2 separate integration tests passed; npm audit reported zero vulnerabilities for this run.
- Docker job passed. These results cover the merged journal citation preview, not the subsequent download increment.
- Real-provider citation accuracy, browser download acceptance and reference-manager import remain unverified.


## Verified main baseline — 2026-12-02

Source commit: `39568110e9b6c15db11e8241ba0ec1140e9e50f0`.
[CI run 46847956520](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/46847956520) passed all four jobs (quality, postgres-integration, web, docker).

- Backend: 230 passed, 7 skipped, 2 warnings; branch-inclusive coverage 92.38% (minimum 80%).
- Separate Redis integration: 1 passed. PostgreSQL integration: 6 passed; migrations through 0005 succeeded.
- Frontend: 97 unit tests passed and 2 separate integration tests passed; build succeeded. npm audit reported zero vulnerabilities for this run.
- Python installs are locked, CI and Docker use matching uv versions; immutable action and image pins are implemented with the documented Keycloak exception.
- These checks do not verify the new token-refresh behavior against a real Keycloak instance or certify production readiness.

## Historical verified baseline — 2026-12-01

Source commit: `6b558de45c18983eba4b8fbed20661930d5b3648`.
[CI run 46714931706](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/46714931706) completed successfully.

- Backend: 193 passed, 7 skipped; branch-inclusive coverage 92.53% (required minimum 80%).
- Separate disposable Redis rate-limit integration: 1 passed.
- PostgreSQL integration: 6 passed; Alembic upgrade succeeded.
- Ruff lint/format, strict mypy, frontend TypeScript/unit tests, Redis session integration and Next.js build passed.
- Web npm audit reported zero vulnerabilities at the time of this run; this is not a continuing guarantee.
- Docker job passed, including image builds, loopback ingress checks and synthetic recovery/release checks.

These results apply to the recorded commit, not automatically to later revisions. The separate real-provider browser workflow is not part of normal PR CI.

## Verified live registry candidates — 2026-12-16

[Manual CI run 49881988799, attempt 1](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/49881988799) completed successfully (all seven jobs) on protected main commit `3cb027c0afa3cdea54b704fbbcf01e8637af3138`. Both linux/amd64 candidates were pushed, their immutable single-platform manifests matched the signed v2 configuration digests, and the pulled configurations matched again. Cosign keyless signing and verification passed for both registry digests using the expected workflow identity, OIDC issuer and source SHA. GitHub's SLSA v1 provenance generation and gh attestation verification passed for both subjects with expected repository, workflow, source ref, source SHA and hosted runner constraints.

| Subject | Immutable digest | Attestation |
| --- | --- | --- |
| ghcr.io/ipekgulsencelik/evidenceos-api | sha256:785d468944661b41974425b8b184665745cd1f8d98ca312d38881b17e46549a5 | [82433807](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/attestations/82433807) |
| ghcr.io/ipekgulsencelik/evidenceos-web | sha256:9b6298b92379ff2954e8e9d4dc988125c490423a455b609e5c55850a3ee406f3 | [82433867](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/attestations/82433867) |

Signed inventory artifact 17040040572 (ZIP digest sha256:515d18dc55c8c88954529dd7240fafe0294a6a4b538c544ffadc39b8e0b00e25, retention until 2027-01-15) and tested image archive 17037509504 (retention until 2026-12-23) were reported by GitHub. The publication job verified the downloaded signed inventory. These records are based on observed CI steps/logs and artifact metadata, not independent downloads or a second verifier.

Release remains unauthorized (explicit `release_authorized: false`). No production deployment, stable tag or promotion occurred. Earlier failed runs are not eligible for promotion. Registry-digest-bound SBOM attestations, full CycloneDX schema validation, independent signature/provenance verification, admission policy, reproducible OS package snapshot and production-specific acceptance remain open. This is SLSA v1 provenance evidence, not a certified SLSA maturity level.

## Remaining verification boundaries

Python dependency resolution is locked at the December 2 baseline; it was not locked on December 1. The frontend uses npm ci and a committed package-lock.json. Image metadata validation is not image provenance, SBOM attestation or a vulnerability scan.

Local and synthetic test evidence is not public deployment approval. See [production readiness](docs/production-readiness.md) for current gates and [supply-chain hardening](docs/supply-chain-hardening.md) for the next acceptance criteria.

Historical foundation evidence (2026-11-21) remains available in Git history.
