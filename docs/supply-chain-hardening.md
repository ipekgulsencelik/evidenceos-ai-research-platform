# Supply-chain hardening — acceptance criteria

Status: partially implemented. No production release authorization.

## A1: Python dependency reproducibility

Status: lockfile committed and enforced (`uv sync --locked`) in both Python CI jobs, `scripts/check.*` and the API Dockerfile. The December 2 main baseline passed full CI, including locked installs and image builds; see [VERIFICATION.md](../VERIFICATION.md). Independent registry-origin and hash review remains pending.

On a trusted machine with package registry access, run from apps/api:

```sh
uv lock
uv lock --check
uv sync --locked
uv run --locked pytest --cov=evidenceos --cov-fail-under=80
```

Review registry origins, resolved versions and hashes before committing uv.lock. Update the API Dockerfile to copy the lockfile and use uv sync --locked --no-dev --no-editable. Update both Python CI jobs and cache keys to require the committed lockfile. Verify the full CI and both image builds. Do not enforce locked installs before a real resolver-generated lockfile is available.

## A2: vulnerability and provenance gates

Status (partial): GitHub Actions are pinned to full commit SHAs (with the
release tag in a comment), and every container image in the Dockerfiles,
Compose files, CI services and test/drill scripts is pinned to its
multi-architecture index digest (`tag@sha256:...`), except the opt-in
Keycloak staging image, which stays on its exact version tag
(`quay.io/keycloak/keycloak:26.8.3`). `.github/dependabot.yml` proposes
weekly updates as reviewable PRs: any GitHub Actions release, but for
container images only digest refreshes and patch releases of the pinned tag.
Dependabot reads Docker tags as versions (`3.12-slim` -> `3.15-slim` is a
"minor" bump), so major and minor image updates are ignored; changing the
Python, Node, uv, PostgreSQL or Redis version is a deliberate change with its
own compatibility or data-migration plan. Locked application dependencies are covered too: the `uv` ecosystem
(`apps/api`, group `api-python`) and the `npm` ecosystem (`apps/web`, group
`web-npm`) receive grouped weekly minor and patch updates. Major versions are
ignored and are upgraded in their own reviewed PR, and `@playwright/test`
minor updates are ignored because each Playwright release supports specific
CI runner images. CI installs the same uv version as the API image (`setup-uv` `version`), and
the `quality` job fails if it differs from `apps/api/Dockerfile`; Dependabot
bumps the Dockerfile only, so update both CI jobs in the same PR. Image references embedded in
workflow `run:` steps and scripts are not covered by Dependabot and must be
updated together with the matching Compose/CI service pin. Pins were
resolved from the upstream registries, not independently re-verified;
scanning, SBOMs and provenance/signature checks below remain open.

Repository security settings (GitHub, enabled 2026-12-16): Dependabot
alerts, Dependabot security updates (automatic fix PRs for known
vulnerabilities, including majors), secret scanning with push protection,
and private vulnerability reporting. These are repository settings, not
files in Git; confirm them under Settings → Advanced Security. Dependabot
alerts cover the locked manifests only and are not an image vulnerability
scan.

Audit locked Python dependencies and both built container images; preserve findings and require accountable, expiring exceptions for unresolved high/critical findings. Generate SBOMs tied to the exact candidate image digests. Pin base images and CI actions to independently verified immutable references. Verify provenance and signatures before promotion. Local image ID checks alone are insufficient.

## Acceptance

- Clean checkout installs without modifying lockfiles.
- Full existing CI passes; no security or recovery regression is disabled.
- Scan results and SBOMs correspond to exact candidate artifacts.
- No credentials, research data or private configuration are included in artifacts.
- No automatic deployment or production approval is introduced.
