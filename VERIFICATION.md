# EvidenceOS verification record

## Verified baseline — 2026-12-01

Source commit: `6b558de45c18983eba4b8fbed20661930d5b3648`.
[CI run 46714931706](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/46714931706) completed successfully.

- Backend: 193 passed, 7 skipped; branch-inclusive coverage 92.53% (required minimum 80%).
- Separate disposable Redis rate-limit integration: 1 passed.
- PostgreSQL integration: 6 passed; Alembic upgrade succeeded.
- Ruff lint/format, strict mypy, frontend TypeScript/unit tests, Redis session integration and Next.js build passed.
- Web npm audit reported zero vulnerabilities at the time of this run; this is not a continuing guarantee.
- Docker job passed, including image builds, loopback ingress checks and synthetic recovery/release checks.

These results apply to the recorded commit, not automatically to later revisions. The separate real-provider browser workflow is not part of normal PR CI.

## Remaining verification boundaries

Python dependency resolution is not locked: no committed API uv.lock exists at this baseline. The frontend uses npm ci and a committed package-lock.json. Image metadata validation is not image provenance, SBOM attestation or a vulnerability scan.

Local and synthetic test evidence is not public deployment approval. See [production readiness](docs/production-readiness.md) for current gates and [supply-chain hardening](docs/supply-chain-hardening.md) for the next acceptance criteria.

Historical foundation evidence (2026-11-21) remains available in Git history.
