# Offline release candidate and Docker image metadata gates

**Status: preparation and synthetic CI checks only. No tagged release, no
container registry publishing, no private key, no cloud deployment and no
production approval.** The deployment pipeline is intentionally absent.

The project already builds `evidenceos-api:ci` and `evidenceos-web:ci`
locally in Docker CI. The new build-time gate checks that those **actual
locally built images** are configured to run as non-root users, expose only
their expected API/web port, contain a non-empty command and have no
obvious credential-bearing environment variable names. A separate Docker CI
step checks that the API image runs as `appuser` and that nothing under
`/app` (code, migrations, virtualenv) is writable by that user, so the API
process cannot modify its own installed code. Image IDs must
match the local content-addressed `sha256:<64-hex>` format. The check
does not print image environment values, credentials or Docker diagnostic
output and will reject an unavailable Docker daemon.

Run on a trusted local Docker build:

```powershell
docker build -t evidenceos-api:ci apps/api
docker build -t evidenceos-web:ci apps/web
python scripts/check_local_image_integrity.py evidenceos-api:ci evidenceos-web:ci
```

**A local Docker image ID is not a registry manifest digest, a signed
provenance statement or a vulnerability/SBOM scan.** These checks cannot
prove that the images will run with a read-only root filesystem, dropped
capabilities, enforced seccomp, signed sources, a verified base-image
digest or a protected runtime secret manager. Supply-chain review must
inspect all of those separately.

## Staging release candidate contract

The separate `scripts/release_candidate_preflight.py` reads a **private,
bounded JSON** staging release proposal. It accepts declarations of:

- A strict release-candidate version such as `v0.2.0-rc.1`, an exact
  40-character source commit, and a nominal successful CI workflow run
  claiming the same commit.
- Exactly two immutably referenced **GHCR** images for this repository,
  each in `ghcr.io/ipekgulsencelik/evidenceos-{api,web}@sha256:<digest>`
  format. Mutable tags including `:latest` are rejected; each image's
  rollback digest must be distinct from its proposed digest.
- Three different named platform/security/data-custodian roles, plus a
  change ticket and records for SBOM review, vulnerability triage,
  migration rehearsal and rollback rehearsal.
- The **staging** environment and `candidate` state only.
  `production`, `approved` and unknown fields are rejected. Values
  supplied in errors are never copied into diagnostic output.

The `deploy/release/release-candidate.example.json` template is
deliberately incomplete, contains no actual image or person identifiers
and is **required to fail** preflight in CI.

A trusted owner may validate a privately reviewed staging declaration:

```powershell
python scripts/release_candidate_preflight.py path/to/private/release-candidate.json <trusted-source-commit-sha>
```

Exit `0` means the **shape and self-declared fields are internally
consistent**, not that approvals or external CI/image evidence have
been verified. Exit `1` signals missing/invalid structural requirements;
exit `2` indicates malformed, duplicate-key, oversized or unreadable
JSON. **Every output always contains** both
`"release_authorized": false` and `"deployment_authorized": false`,
including a fully consistent declaration.

**This validator deliberately does not query GitHub, GHCR, a signature
issuer or the change-management system.** Run IDs, tickets, image digest
ownership and rollback exercise claims are therefore *untrusted
declarations*. A later properly authenticated release controller must
check source/tag/workflow identity, provenance/SBOM signature, image
digests, vulnerability waivers, real approver authority, migration
compatibility, backups and a tested rollback independently.

## Required deployment and rollback procedure (not automated)

1. On an authorized release branch, ensure the full CI is green and
   preserve the immutable source SHA and protected workflow run ID.
   Build and scan the **exact candidate image digests**, generate SBOMs,
   and validate image provenance with registry-supported signatures.
2. Validate a cloud-specific **staging** environment and change ticket;
   designate separate platform, security and data custodians. Review
   policy violations, exceptions and expiry dates out of band.
3. Rehearse database migrations with representative synthetic staging
   data. For destructive/irreversible migrations, use an approved
   expand/contract plan. Preserve the last known-good immutable API
   and web image references and verify rollback *before* cutover.
4. Deploy only using a **separate, authenticated, human-approved**
   promotion mechanism with independently verified commit, registry
   digest and backup state; observe ingress, auth/session, database,
   logs/alerts and the rollback route.
5. In a rollback, suspend further schema-changing migrations, evaluate
   compatibility, restore the previous digests through the actual
   deployment controller and test the application. Database restore/PITR
   is not automatic and requires an incident-approved separate operation.

Passing repository CI is **not a production go/no-go decision**. The
[production-readiness checklist](production-readiness.md) remains open
for managed deployment, TLS/OIDC policies, immutable offsite backups,
KMS, live alerting, independent restore measurements, actual container
vulnerability scans/signatures and accountable release ownership.
