# Supply-chain hardening — acceptance criteria

Status: partially implemented. No production release authorization.

## A1: Python dependency reproducibility

Status: lockfile committed and enforced (`uv sync --locked`) in the Python CI jobs, `scripts/check.*` and the API Dockerfile. The December 2 main baseline passed full CI, including locked installs and image builds; see [VERIFICATION.md](../VERIFICATION.md). Independent registry-origin and hash review remains pending.

On a trusted machine with package registry access, run from apps/api:

```sh
uv lock
uv lock --check
uv sync --locked
uv run --locked pytest --cov=evidenceos --cov-fail-under=80
```

Review registry origins, resolved versions and hashes before committing uv.lock. Update the API Dockerfile to copy the lockfile and use uv sync --locked --no-dev --no-editable. Update all Python CI jobs and cache keys to require the committed lockfile. Verify the full CI and both image builds. Do not enforce locked installs before a real resolver-generated lockfile is available.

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
bumps the Dockerfile only, so update all Python CI jobs in the same PR. Image references embedded in
workflow `run:` steps and scripts are not covered by Dependabot and must be
updated together with the matching Compose/CI service pin. Pins were
resolved from the upstream registries, not independently re-verified;
artifact SBOMs and provenance/signature checks remain open.

Repository security settings (GitHub, enabled 2026-12-16): Dependabot
alerts, Dependabot security updates (automatic fix PRs for known
vulnerabilities, including majors), secret scanning with push protection,
and private vulnerability reporting. These are repository settings, not
files in Git; confirm them under Settings → Advanced Security. Dependabot
alerts cover the locked manifests only and are not an image vulnerability
scan.

Audit locked Python dependencies and both built container images; preserve findings and require accountable, expiring exceptions for unresolved high/critical findings. Generate SBOMs tied to the exact candidate image digests. Pin base images and CI actions to independently verified immutable references. Verify provenance and signatures before promotion. Local image ID checks alone are insufficient.

## A3: Python runtime dependency audit

The `python-dependency-audit` CI job installs only locked runtime dependencies
on Linux/Python 3.12, excluding the local project, and runs PyPA
`pip-audit==2.10.1` against that environment from an isolated uv tool
environment. Known advisories, skipped package audits (strict mode), or a
scanner failure fail the job. There are no blanket vulnerability exceptions.
The scanner's own transitive dependencies are not locked by this increment.
The job does not audit development dependencies, other platform variants,
OS packages, or container images. It requires network access to package
registries and the advisory service; it does not transmit research data.

Run 49852723628 and subsequent main CI verified this gate on 2026-12-16.
Resolve findings
through a reviewed lockfile update; do not suppress an advisory or bypass a
failed audit to merge. Artifact SBOMs and provenance remain open.

## A4: Main branch governance (operator action required)

The repository's `main` branch was unprotected at the 2026-12-16 review.
This document does not change GitHub settings. In Settings → Rules → Rulesets,
create an active branch ruleset targeting the default branch (or use branch
protection). Require a pull request and the following CI job checks after
they have appeared in GitHub:

- `quality`
- `postgres-integration`
- `web`
- `docker`
- `python-dependency-audit`

Require the branch to be up to date before merging, block force pushes and
branch deletion, and avoid routine administrator bypass. For the current
single-maintainer workflow, do not require an independent reviewer until a
second eligible reviewer is available; this is not an independent review
policy. Revisit that exception before an external pilot. Confirm exact
status-check names and GitHub Actions as the check source in the UI.
Record the active ruleset and verify that a test PR with a failed check
cannot merge and that a normal PR with all successful checks can merge.
Do not use a direct push to main for this verification.

## A5: Built container vulnerability gate

The existing `docker` CI job scans the exact locally built
`evidenceos-api:ci` and `evidenceos-web:ci` images after its existing
integration and integrity checks. Aqua Trivy action v0.36.0 is pinned to
upstream commit `ed142fd0673e97e23eac54620cfb913e5ce36c25`; its scanner
version is explicitly v0.70.0. The action and its installer references
were checked against upstream source; this is not an independent binary
provenance attestation.

The policy scans OS and library vulnerabilities, fails on HIGH or CRITICAL
findings (including unfixed findings), and disables ignore-file exceptions.
The local Docker image source is selected explicitly; no image is pushed.
The second scan runs even if the first fails, unless CI is cancelled.
Scanner setup, database downloads and scan errors also fail the job.
Results are retained in CI logs; database freshness depends on the
upstream advisory service. The scanner cache is disabled and the scan
is time-bounded. No live research providers are contacted.

Review both reports before merging. Remediate by reviewing base-image
and locked dependency updates, or record a separately reviewed, narrowly
scoped, expiring exception policy before any exception is introduced.
No exception mechanism is added here. This gate is not an SBOM,
registry digest attestation, signed provenance, secret scan or complete
security assessment. The first successful CI result must be verified
before marking this gate complete.

### First scan and runtime remediation

PR #138 initial run 49853572317 reported Debian OS 60 HIGH findings,
uv and uvx each 5 HIGH / 1 CRITICAL, Alpine OS 7 HIGH, and bundled npm
dependencies 34 HIGH / 1 CRITICAL. Counts are package findings, not
unique CVEs or proof of exploitability. Both image gates failed.
The API now builds its virtual environment in a separate stage on the
same pinned Python base, and copies only the application directory to
runtime. The Web image removes npm, Corepack and Yarn tooling from the
final filesystem; Node remains. CI checks their absence and exercises
the existing migration and full-stack tests. Removing packages from
the final filesystem is not a guarantee that their bytes are absent
from inherited image layers.

At this stage, base OS findings remained unresolved. Some have fixes and some have no
published fixed version in the scan database. Keep immutable base
references; review refreshed upstream image digests or a separately
approved reproducible OS patch strategy. Do not infer that removing
build tools will make the vulnerability gate green. No ignored CVEs,
severity relaxation or bypass is introduced. A new scan is required
to measure the actual effect.

### Second scan and targeted OS patches

Run 49854601375 confirmed that uv/uvx and npm findings disappeared:
60 HIGH Debian and 7 HIGH Alpine findings remained, with no CRITICAL
findings in either image. All four other CI jobs passed. The Docker
job failed as intended because HIGH findings still exist.

The next increment pins explicit fixed OS package versions reported by
Trivy (glibc, OpenSSL, zstd and shadow on Debian; BusyBox and OpenSSL on
Alpine). These are direct package version constraints, not a complete
snapshot or lock of the OS package repository. Availability and
dependency resolution must be verified by the next build. If an exact
version is unavailable or superseded, review the replacement; do not
fall back to an unrestricted upgrade. Some advisories still have no
published fixed version. No waiver, CVE ignore or change to the gate
is authorized by this increment. Re-run the complete CI and record
remaining findings before considering any release.

### Historical Alpine API experiment

PR #140 evaluated Python 3.12 on Alpine 3.24/musl.
The committed lockfile contains musllinux wheels for key native
dependencies (asyncpg, cryptography, cffi, greenlet, pydantic-core,
SQLAlchemy and MarkupSafe). Runtime compatibility is not established
by wheel availability alone.

The initial experiment resolved the official Python image index in CI, logged
its digest, and passed that exact reference into the Docker build.
The literal digest was subsequently pinned before integration into #138. The candidate keeps
the non-root UID, removes uv from runtime, uses the verified Alpine
package version constraints, and checks file writability using Python
instead of GNU find. All existing integration, resource and Trivy gates
remain required. No production release authorization.

### Alpine candidate verification and pinned follow-up

Run 49856689300 passed all four non-Docker jobs and all pre-scan Docker
functional checks, including PostgreSQL migration, Redis admission,
HTTP/resource and full-stack workload checks. The Web scan passed.
The Alpine API scan reported 19 HIGH / 0 CRITICAL, down from 49 HIGH
on Debian. The 19 findings are in krb5-libs and sqlite-libs with fixed
versions listed in the scanner report.

The official Python image index resolved during that run is now pinned
literally in the Dockerfile: `python:3.12-alpine3.24@sha256:c5ba3deef00c7758561a0f03c26f44f10589263d40e732b8748e0d1f38f6dd89`.
The experimental build argument is removed, restoring normal Docker
and Compose build entry points. Direct package constraints for
krb5-libs=1.22.3-r0 and sqlite-libs=3.54.1-r0 are added. Registry
resolution was observed in CI, not independently attested. The new
locked candidate requires a complete fresh CI run; neither patched
package availability nor a clean scan is assumed. No CVE ignores,
severity changes or release approval.

### Alpine repository version rollover

Run 49857614372 failed during apk resolution, before either image scan.
The repository now offers krb5-libs=1.22.4-r0 and sqlite-libs=3.54.1-r1
instead of the earlier fixed versions. This follow-up pins the newer
versions explicitly based on the resolver log, retaining the exact base
image digest and strict scan policy. All four non-Docker CI jobs passed.
The next build and full scans are required; version availability alone
does not prove vulnerability remediation.

### Verified clean candidate (2026-12-16)

[CI run 49858275391](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/49858275391)
at commit `d19d17f58e12bdaa8203bd1b186ac7cb8d2b6b37` passed all five
jobs, including both Trivy image scans (0 HIGH / 0 CRITICAL each),
with no exclusions. The final Alpine API candidate preserves the
existing non-root, resource, HTTP, migration and full-stack gates.
PR #140 was merged into the #138 integration branch, not main.
Integration run 49859080468 passed all five jobs and #138 merged into main
at ea20ff66f1cbd762e6df91e8d0fd8b4627c2c099.

The package count fell from 114 to 0 at this scan point; this does not
mean the images are free of all vulnerabilities, or that future scans
will remain clean. Direct OS version pins are not a full OS lockfile or
repository snapshot. Registry provenance, artifact SBOMs, signed
attestations, other platform builds and production acceptance remain open.
Issue #139 was closed after the Alpine alternative merged; this does not
claim the Debian packages were patched.

## A6: Local image CycloneDX inventories

After both strict Trivy gates pass, the Docker job uses the already installed
Trivy v0.70.0 to generate CycloneDX JSON inventories of the local API and Web
image IDs. The generator verifies each tag still points to the same image,
checks the container root, a bounded nonempty component list and expected
OS/application packages (BusyBox and FastAPI/Next.js), then records the
CI commit, local Docker image ID, component count and SHA-256 of each
SBOM in a separate manifest. These checks are structural, not full
CycloneDX schema validation or a proof of inventory completeness.

Only the two SBOMs and manifest are uploaded, with 30-day retention,
using a commit-pinned artifact action. Generation, validation or upload
failure blocks the Docker job. No credentials or application data are
intentionally included; package metadata is disclosed in CI artifacts.
No registry publish, signing, or deployment is introduced. Local Docker
image IDs are config digests, not registry manifest digests; this
unsigned CI manifest is not a signed provenance attestation. Registry
binding, independent schema validation and signed promotion evidence
remain separate gates. Verify actual CI artifacts before acceptance.

## A7: Keyless signing of local SBOM evidence

The separate `sign-sbom` job runs only on a push to this repository's
main branch after all five CI jobs succeed. PRs do not receive signing
permissions; their Docker job runs offline manifest verification tests
and validates the generated bundle. The signing job downloads the exact
named artifact from its Docker dependency in the same run, checks its
expected commit, file set, component counts and SHA-256 hashes, then
signs the manifest using Cosign v3.1.6, installed by a commit-pinned
Sigstore action. The version was selected from upstream security releases.

The keyless signature uses GitHub OIDC, Fulcio and public Sigstore
transparency services. Repository/workflow identity and signature evidence
may be publicly visible; the manifest contains only public project build
metadata, not credentials or research data. Verification requires the
exact main CI workflow identity, GitHub issuer and expected workflow SHA.
No verification bypass is enabled. The signed artifact includes the
two SBOMs, manifest and Sigstore bundle and expires after 30 days.
No persistent signing key, registry publication or deployment is added.

For independent verification, place the three original inventory files
in a directory without the Sigstore bundle; keep the bundle alongside it.
Run `cosign verify-blob --bundle manifest.sigstore.json --certificate-identity https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/.github/workflows/ci.yml@refs/heads/main --certificate-oidc-issuer https://token.actions.githubusercontent.com --certificate-github-workflow-sha EXPECTED_SHA inventory/manifest.json`,
then run `GITHUB_SHA=EXPECTED_SHA python scripts/verify_ci_sboms.py inventory`.
Obtain EXPECTED_SHA independently from the trusted CI run. This signs
local inventory evidence, not OCI registry images or SLSA provenance.
Full schema validation and registry digest binding remain open. PR CI
cannot validate live keyless signing: verify the first main push signing
job and its artifact separately. Main branch protection is still required
for meaningful governance of the signing identity.

### Verified main SBOM signature

Run 49861997109 attempt 2 passed all six jobs, including Cosign v3.1.6
keyless signing, exact workflow/issuer/SHA verification and signed artifact
17030960813. Attempt 1 failed on a GitHub download HTTP 504 before
signing. Independent artifact download verification is still open.

## A8: Opt-in registry candidates and provenance

CI now offers a manual workflow_dispatch input publish_candidate (default
false). Only the canonical repository's protected main ref is eligible;
the Docker job fails if an explicit publication request violates this
policy. Repository ruleset 29722919 was verified active on 2026-12-16:
default branch, PR-only changes, conversation resolution, strict up-to-date
checks (quality, postgres-integration, python-dependency-audit, web, docker),
deletion and force-push restrictions, no bypass actors. Independent approval
count remains zero for the single-maintainer workflow. A protected-ref flag
alone does not prove these requirements; a blocked-merge acceptance test
remains open.

After the existing tests and scans, only an eligible manual run exports
the exact locally tested images (7-day artifact retention). The separate
publication job requires successful Docker and SBOM signing jobs, verifies
the same-run signed SBOM manifest, loads the archived images, checks both
local config IDs before pushing, and publishes unique candidate tags
including commit/run/attempt. The pushed manifest must be single-platform,
contain the original config digest, and pull back to the same local
image ID. No rebuild occurs between testing and publication.

The job signs the immutable registry digests with Cosign and verifies
the expected main workflow, OIDC issuer and SHA. The pinned GitHub
actions/attest v4.2.2 action generates SLSA v1 build provenance
for each digest; gh attestation verify checks repository, signer workflow,
source ref, source SHA and GitHub-hosted runner requirement. This is an
implementation candidate, not an independently assessed SLSA level.
No latest/stable tags, public visibility change, release approval or
deployment is performed. A failed run can leave partially published
candidate images or attestations; consumers must never promote candidates
from unsuccessful runs. Registry access, permissions, artifact layout,
signature and provenance interoperability require a real manual run.
No registry-bound SBOM attestation or production admission controller is
added in this increment. No manual publication is initiated by this PR.

### First live registry attempt and diagnostic follow-up

Manual run 49869823561 passed the six prerequisite jobs, verified the
signed evidence, loaded the tested images and authenticated to GHCR.
The publication step failed with registry "denied"; signing and SLSA
attestation steps were skipped. The maintainer observed an API package
associated with the repository, publicly visible with no tagged versions,
and Actions access already set to Admin for this repository. The Web package
was not listed. Treat any partial artifacts as unapproved. The exact
failing Docker operation and root cause remain unverified.

The diagnostic follow-up adds fixed per-image operation labels to the
publication script, including push, digest parsing, immutable manifest
inspection and pull, and reports subprocess failure/timeout without
printing captured stdout or command arguments. Existing Docker stderr is
unchanged. No authentication scope, branch policy, package visibility,
binding checks or failure behavior is relaxed. Offline regression tests
cover failed and timed-out subprocess diagnostics. A new protected-main
manual run after successful CI is required; no automatic retry or release
promotion is introduced.

### Second manual attempt

Run 49873973166 passed all six prerequisite jobs. GHCR authentication,
API candidate push, push digest parsing and immutable manifest inspection
succeeded; manifest binding failed before the API pull or Web publication.
No image signing or provenance ran. A partial unsigned API candidate may
remain in GHCR. Do not promote it.

The next increment exposes fixed validation failure reasons without
printing untrusted registry bodies or credentials. The historical tag was inspected without credentials in PR run
49875040688: it returned an index rather than a single-platform manifest.
This mutable-tag observation is consistent with the original immutable
manifest rejection; it is not independent verification of the original
digest. The temporary read-only probe is removed before merge.

The follow-up explicitly checks both loaded images are linux/amd64 before
any push and uses Docker API 1.46+ `docker push --platform linux/amd64`
to publish the tested platform rather than its parent index. Docker's
platform-specific push does not preserve index-associated attestations;
the separate explicit Cosign and SLSA steps remain mandatory. The original
local config ID, strict manifest media type, layer digest and post-pull ID
checks are unchanged. No fallback to a different platform or index is
allowed. A fresh full CI and protected-main live run are required.
Other architectures are not authorized by this increment.

### December 16 Alpine package rollover during registry fix

PR #146 run 49875800039 passed all four non-Docker jobs and built the
API, but Web image build failed in apk resolution: its repository offered
BusyBox and ssl_client 1.37.0-r34 instead of the pinned 1.37.0-r32.
The resolver also reported the installed busybox-binsh dependency.
Both runtime Dockerfiles now pin the observed newer versions to keep
the shared package policy consistent. Other pins and base-image digests
are unchanged. Matching transitive dependency availability and successful
resolution for both images still require CI. The strict HIGH/CRITICAL
gates remain unchanged; this change is not proof of a clean scan.
No unrestricted upgrade, fallback, exemption or registry release is added.
The platform-specific publication fix still requires a live run.
Repeated upstream package rollover demonstrates the need for a reviewed
immutable package snapshot strategy; it is not implemented here.

### Third manual attempt and config identity correction

Run 49878178207 passed all six prerequisites, verified the loaded platforms,
pushed the API single-platform manifest and fetched it by digest. Validation
failed because its config digest differed from the signed local Docker ID.
No Web publication, image signature or provenance was reached. Partial API
candidates remain unapproved. Docker containerd stores can identify images
by their index or manifest digest instead of the configuration digest; this
is a plausible explanation, not independent proof of the original mismatch.

Inventory schema v2 records both the local Docker ID and SHA-256 of the
exact linux/amd64 config bytes from a platform-specific Docker save archive.
The config parser reads bounded regular members without extracting files,
checks the digest-addressed name, platform and rootfs diff IDs. Generation
retains local-ID checks around export and Trivy inventory. The signed
manifest binds the config digest. Publication requires v2, checks both
loaded IDs and config digests before pushing either image, compares the
registry manifest's config digest to the signed config digest, and repeats
config hashing after pulling the immutable registry digest. It does not
compare an index ID to a config digest or a platform manifest ID. Historical
v1 inventory verification is retained for audit only, never publication.
Archive format and Docker API interoperability must be proven by CI and
a new protected-main manual run. No security gate, registry signature or
provenance requirement is waived.

## Verified live registry candidates — 2026-12-16

[Manual CI run 49881988799, attempt 1](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/actions/runs/49881988799) completed successfully (all seven jobs) on protected main commit `3cb027c0afa3cdea54b704fbbcf01e8637af3138`. Both linux/amd64 candidates were pushed, their immutable single-platform manifests matched the signed v2 configuration digests, and the pulled configurations matched again. Cosign keyless signing and verification passed for both registry digests using the expected workflow identity, OIDC issuer and source SHA. GitHub's SLSA v1 provenance generation and gh attestation verification passed for both subjects with expected repository, workflow, source ref, source SHA and hosted runner constraints.

| Subject | Immutable digest | Attestation |
| --- | --- | --- |
| ghcr.io/ipekgulsencelik/evidenceos-api | sha256:785d468944661b41974425b8b184665745cd1f8d98ca312d38881b17e46549a5 | [82433807](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/attestations/82433807) |
| ghcr.io/ipekgulsencelik/evidenceos-web | sha256:9b6298b92379ff2954e8e9d4dc988125c490423a455b609e5c55850a3ee406f3 | [82433867](https://github.com/ipekgulsencelik/evidenceos-ai-research-platform/attestations/82433867) |

Signed inventory artifact 17040040572 (ZIP digest sha256:515d18dc55c8c88954529dd7240fafe0294a6a4b538c544ffadc39b8e0b00e25, retention until 2027-01-15) and tested image archive 17037509504 (retention until 2026-12-23) were reported by GitHub. The publication job verified the downloaded signed inventory. These records are based on observed CI steps/logs and artifact metadata, not independent downloads or a second verifier.

Release remains unauthorized (explicit `release_authorized: false`). No production deployment, stable tag or promotion occurred. Earlier failed runs are not eligible for promotion. Registry-digest-bound SBOM attestations, full CycloneDX schema validation, independent signature/provenance verification, admission policy, reproducible OS package snapshot and production-specific acceptance remain open. This is SLSA v1 provenance evidence, not a certified SLSA maturity level.

## Acceptance

- Clean checkout installs without modifying lockfiles.
- Full existing CI passes; no security or recovery regression is disabled.
- Scan results and SBOMs correspond to exact candidate artifacts.
- No credentials, research data or private configuration are included in artifacts.
- No automatic deployment or production approval is introduced.
