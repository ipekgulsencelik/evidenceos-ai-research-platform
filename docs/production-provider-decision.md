# EvidenceOS provider selection ADR — staging backup / disaster recovery

**Status: NOT DECIDED; NOT DEPLOYED; NOT PRODUCTION-APPROVED.**
The last several milestones implemented safe, synthetic PostgreSQL recovery
tests and an offline alarm protocol. This ADR starts the **real procurement
and staging infrastructure decision**, instead of adding another local
HTTP notifier. No cloud account is selected or billed by this change.

## Decision at hand

Choose one managed PostgreSQL 16 provider, its supported PITR mechanism,
**independently protected immutable backup copy**, encryption/key service,
identity/network model and monitoring destination for **synthetic staging**
first. Only after staging acceptance and independent security/data-
residency approval should a production plan be proposed.

| Candidate | Managed PostgreSQL | Official recovery documentation | Required separate investigation |
| --- | --- | --- | --- |
| AWS | Amazon RDS for PostgreSQL | [RDS automated backups and PITR](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithAutomatedBackups.html), [restore to specified time](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_PIT.html) | AWS Backup locked vault / immutable recovery points, cross-account access, continuous PITR vs snapshot copies, cost and KMS restore grants |
| Google Cloud | Cloud SQL for PostgreSQL | [Cloud SQL backup options](https://docs.cloud.google.com/sql/docs/postgres/backup-recovery/backup-options), [PITR](https://docs.cloud.google.com/sql/docs/postgres/backup-recovery/pitr) | Which backup-vault protections apply to this edition/region, CMEK key custody, recovery permissions, point-in-time restrictions |
| Azure | Azure Database for PostgreSQL Flexible Server | [backup and restore](https://learn.microsoft.com/en-us/azure/postgresql/backup-restore/concepts-backup-restore), [service reliability](https://learn.microsoft.com/en-us/azure/reliability/reliability-database-postgresql) | Which immutable/geo-redundant vault policies apply to this server SKU/region, separate backup facility, key-access recovery and cost |

This is a **shortlist, not a ranking**. Provider features, pricing,
retention limits and geographic availability can vary by region,
edition, service SKU and date. Recheck official docs and validate actual
quotas before procurement. Do not assume that a provider's daily
snapshot, PITR or encrypted storage automatically establishes offsite
immutability or independent key recovery. In particular **PITR continuity
and immutable snapshot retention are separate controls**.

## Selection criteria and owner evidence

A decision needs a private architecture-change record with:

1. **Recovery objectives**: business-approved maximum data loss (RPO)
   and incident-to-safe-service RTO; measured on representative sizes,
   not inferred from the CI two-row synthetic drill. Include expected
   dataset volume, WAL/write rate and a realistic restored API/RBAC test.
2. **Data residency & governance**: documented location and access
   model for research data, processing/subprocessors and cross-region
   copies; legal/data-custodian review, including applicability of KVKK
   and contractual constraints. A European region alone is NOT a
   compliance opinion.
3. **Failure domains**: isolated backup account/project/subscription,
   backup copy protected from app administrators and compromised
   credentials, immutability configuration and independent recovery
   principal; deleted/locked key behavior must be exercised.
4. **Security**: private PostgreSQL endpoint, least-privilege
   read-only backup/catalog monitor, managed key rotation and emergency
   recovery, encryption in transit, restricted egress and independent
   approvers for restoration/cutover.
5. **Operational support**: authenticated backup inventory/WAL continuity
   API, scheduled alert delivery with a tested on-call route and service
   outage alarms, recovery drills on a **new** isolated target,
   restore-to-point and rollback ability.
6. **Cost and procurement**: comparable monthly estimates for Postgres,
   primary storage, retained immutable copies, WAL storage, I/O,
   network/cross-region transfer, KMS, monitoring, restores and test
   environments. Include taxes/currency and budget cap. **No prices
   are hard-coded or assumed in this repository.**
7. **Separation of duties**: platform owner, security reviewer and data
   custodian; two independent organizational roles at minimum. Record
   private review ticket identifiers; no passwords, user names, cloud
   resource IDs, project datasets or access tokens in Git.

## Offline planning preflight

`deploy/backup/provider-decision.example.json` is **intentionally
invalid** (provider/region/roles unselected and an extra warning key).
The earlier `deploy/backup/recovery-policy.example.json` is likewise
intentionally invalid (RPO/RTO/owner declarations unfinished). Never
patch these public examples into fictional "approved" values to make
CI green.

Once real review decisions are available, keep copies of both plans in
a secure private change record and check their shapes locally:

```powershell
python scripts/backup_policy_contract.py path/to/private/recovery-policy.json
python scripts/backup_provider_preflight.py path/to/private/recovery-policy.json path/to/private/provider-decision.json
```

The preflight rejects unknown fields, unsupported provider/service
mismatches, production as an environment (it requires **staging**),
placeholder owners, missing explicit control requirements, missing
ticket IDs or a positive spending cap, and a backup policy that fails
the existing validator. Provider-specific *reference strings* are
fixed in code, but this validator **cannot prove** these services are
available in the selected region, configured, paid for, immutable,
compliant, or able to meet the chosen RPO/RTO.

Exit codes: `0` = *internally consistent draft declaration*;
`1` = incomplete or conflicting declarations; `2` = malformed JSON
or unreadable/oversized files. **All outcomes explicitly carry
`deployment_authorized: false`**. This contract cannot provision any
cloud resource or create production credentials.

## After the provider decision

The authorized operator must separately create a **new isolated
synthetic staging** account/project/subscription, managed PostgreSQL
16, private networking, KMS and immutable offsite backup configuration
through an approved infrastructure-as-code plan, with change approval
before apply. Observe actual backup catalog records and independent
WAL coverage. Run a new-target restore, compare counts/schema/RBAC/
audit and measure recovery-point age and end-to-end service RTO.
Implement and test a real provider-specific delivery channel and
provider-authenticated receipt adapter. Store confidential evidence
and costs in the private change system, not CI artifacts.

Follow [backup architecture](backup-architecture-proposal.md),
[operator runbook](backup-recovery-runbook.md), and
[production readiness](production-readiness.md). **Issue #38 remains
open until real recovery controls are deployed and measured.**
