# Supply-chain hardening — acceptance criteria

Status: proposed, not implemented. No production release authorization.

## A1: Python dependency reproducibility

Status: lockfile committed and enforced (`uv sync --locked`) in both Python CI jobs, `scripts/check.*` and the API Dockerfile. Pending: a green full CI run and recorded image builds for the lockfile commit.

On a trusted machine with package registry access, run from apps/api:

```sh
uv lock
uv lock --check
uv sync --locked
uv run --locked pytest --cov=evidenceos --cov-fail-under=80
```

Review registry origins, resolved versions and hashes before committing uv.lock. Update the API Dockerfile to copy the lockfile and use uv sync --locked --no-dev --no-editable. Update both Python CI jobs and cache keys to require the committed lockfile. Verify the full CI and both image builds. Do not enforce locked installs before a real resolver-generated lockfile is available.

## A2: vulnerability and provenance gates

Audit locked Python dependencies and both built container images; preserve findings and require accountable, expiring exceptions for unresolved high/critical findings. Generate SBOMs tied to the exact candidate image digests. Pin base images and CI actions to independently verified immutable references. Verify provenance and signatures before promotion. Local image ID checks alone are insufficient.

## Acceptance

- Clean checkout installs without modifying lockfiles.
- Full existing CI passes; no security or recovery regression is disabled.
- Scan results and SBOMs correspond to exact candidate artifacts.
- No credentials, research data or private configuration are included in artifacts.
- No automatic deployment or production approval is introduced.
