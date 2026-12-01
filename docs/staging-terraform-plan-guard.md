# Staging Terraform plan guard — offline, create-only acceptance

**Status: proposal-stage defensive test, no Terraform provider installed,
no cloud plan generated, no resource deployed, no production approval.**

Issue #38 requires a real managed PostgreSQL backup and recovery stack.
[Provider selection](production-provider-decision.md) must first identify
an approved cloud account, region, budget, recovery objectives and owners.
The new `scripts/staging_terraform_plan_guard.py` adds an offline,
fail-closed check for the **saved JSON representation of a new synthetic
staging Terraform plan**, once an approved operator prepares one.

## Why this scanner exists

HashiCorp's [Terraform JSON Output Format](https://developer.hashicorp.com/terraform/internals/json-format)
defines `resource_changes[].change.actions`. Both
`["delete","create"]` and `["create","delete"]` are destructive
replacement sequences. The guard accepts **only `["create"]`** in its
initial-staging review, with `before=null`. It rejects imports,
modifications, destruction, replacement, detected drift, deferred
changes, changed root outputs and empty plans.

After selecting an authorized staging cloud and preparing a private
saved Terraform plan, a trusted operator can inspect its JSON *without
applying it*. For example, **in an approved private operator environment**
(the command is illustrative; do not run it in public CI):

```powershell
terraform show -json path/to/private/tfplan > path/to/private/tfplan.json
python scripts/staging_terraform_plan_guard.py path/to/private/recovery-policy.json path/to/private/provider-decision.json path/to/private/tfplan.json
```

**Terraform's JSON plan may contain plaintext passwords, credentials,
connection strings, research data or sensitive configuration values.**
Keep `tfplan`, `tfplan.json` and full state files out of Git,
public CI logs, build artifacts and chat transcripts; protect their
storage and destroy them after approved review. Never paste their content
into GitHub issues.

## What the offline guard checks

- The existing recovery policy and provider decision are structurally
  consistent and restricted to **staging**. The selected Terraform
  resource provider must match the decision (AWS, Google or Azure).
- The Terraform JSON schema **format_version 1.2** must be present;
  unknown formats are blocked until the parser is reviewed.
- Each managed resource change must be **new create only**; any detected
  drift, replacement, import, output change or deferred resource
  blocks this very first-stage approval draft. Any nonempty prior Terraform
  state also requires separate operator review.
- The previewed `planned_values.root_module` (including nested child
  modules) must match exactly the identities of changed resources, with
  no duplicate addresses. Omitted or inconsistent planned values fail
  closed; do not provide hand-edited or partial Terraform plan JSON.
- Only the **one managed PostgreSQL resource type** for the chosen
  provider is inside this narrowly tested acceptance scope. A resource
  with the same provider prefix but an unreviewed type (such as IAM,
  security group, VM, storage bucket, or executable provisioner) fails
  closed. Infrastructure *supporting* the database requires separate
  provider-specific IaC security review and must not be passed through
  this limited guard as an approved plan.
- Exactly one visible managed PostgreSQL service resource must exist.
  The declared database must have deletion protection, staging tagging
  and baseline private/backup settings:
  - RDS: `publicly_accessible=false`, `storage_encrypted=true`,
    `backup_retention_period>=7`.
  - Cloud SQL: `ip_configuration.ipv4_enabled=false`, enabled backups
    and `point_in_time_recovery_enabled=true`.
  - Azure PostgreSQL Flexible Server:
    `public_network_access_enabled=false`, retention at least 7 days.
- Visible publicly routable CIDR strings (including narrower public
  ranges such as `8.8.8.0/24`), true public endpoint flags or unknown
  security-critical fields are rejected. Private CIDRs do not imply
  a verified private network or security group.
- Any sensitive flag in Terraform `change.after_sensitive` is blocked
  pending private human review, including nested fields. Obvious
  credential-bearing top-level `after` attributes are also rejected.
  Never confuse a missing flag in a hand-authored sample with proof
  that a real saved Terraform plan contains no secrets.
- A compact, fixed-code report is emitted. Resource addresses,
  state values, cloud identifiers, URLs, passwords and Terraform
  diagnostics are **never repeated by the scanner**.

**This is a conservative partial policy check, not a proof of security.**
It cannot prove private network topology across modules, nested IAM
grants, cloud firewall semantics, DNS, actual KMS policy, immutable vault
configuration, RPO/RTO, tagging on every supporting resource, exact
provider schema/version or server availability. Some provider-specific
attributes can be represented as unknown or nested blocks and require
a human cloud-security reviewer. The scanner's database-only resource
allowlist intentionally does **not** validate or approve a deployable
multi-resource VPC/IAM/KMS design; an isolated real PostgreSQL service
will generally need separately reviewed networking, security policies
and managed key configuration.

## Interpretation of results

```json
{
  "schema_version": 1,
  "status": "synthetic_plan_checks_consistent_unattested",
  "deployment_authorized": false,
  "errors": []
}
```

Exit code `0` means **synthetic visible checks passed but remain
unattested**. Exit `1` indicates one or more static safety errors; `2`
means unreadable, malformed, duplicate-key or over-2-MiB input. For all
outcomes, `deployment_authorized=false`: nothing in this PR invokes
`terraform apply`, creates credentials, connects to an account or
permits a release. Do not treat a clean plan as authorization to
provision resources.

The committed
`deploy/backup/staging-plan.example.json` is deliberately empty and
must fail. The repository uses it only as an unsafe fixture and tests
synthetic create/delete/change, public network, drift, provider mismatch,
secret field, mismatched planned-values, hidden extra managed IAM/
network resources, prior-state access and backup-protection scenarios
in CI.

## Next actual infrastructure milestone

An accountable owner selects a provider and region, establishes budget
and data-governance approvals, and opens a *separate* infrastructure
change. A least-privileged operator prepares reviewed, private Terraform
modules for a new **synthetic-only staging project** with protected
PostgreSQL, offsite immutable backup storage, a separate KMS restore
principal, monitoring and provider-authenticated recovery receipts.
Cost/plan review and human approval precede any `apply`. Verify a
restoration into a distinct database, schema/RBAC/audit checks and
incident-to-safe-return RPO/RTO measurements. Issue #38 remains open
until those real controls are demonstrated and independently approved.
