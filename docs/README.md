# EvidenceOS documentation index

Every guide in `docs/` is listed here once, grouped by topic. Most operations
documents describe designs, references or synthetic checks, not a deployed
system; see [production readiness](production-readiness.md) for what is
actually approved (nothing is production approved yet).

## Start here

- [Master roadmap](roadmap.md)
- [Production readiness: controlled pilot gate](production-readiness.md)
- [Architecture](architecture/README.md) · [ADR 0001: modular monolith](adr/0001-modular-monolith.md) · [API guide](api/README.md)
- [Verification record](../VERIFICATION.md)

## Research features

- [Evidence review and metadata matrix](evidence-review.md)
- [PDF document intelligence](pdf-document-intelligence.md)
- [Scientific literature intelligence](scientific-literature-intelligence.md)
- [Literature review quality and matrix UX](literature-review-quality.md)
- [Research workspace](research-workspace.md)
- [Research library and coverage candidates](research-library-gap-analysis.md)
- [Semantic research gap intelligence](semantic-research-gap-intelligence.md)
- [Research methodology intelligence](research-methodology-intelligence.md)
- [Research quality and bias checklist](research-quality-bias-intelligence.md)

## Citations and bibliography

- [Bibliography export](bibliography-export.md)
- [Citation export resource limits](citation-export-resource-limits.md)
- [Persistent citation library](persistent-citation-library.md)
- [Crossref author enrichment](crossref-author-enrichment.md)

## Identity and access

- [Security modes (local single-operator foundation)](security-foundation.md)
- [OIDC browser login: Authorization Code + PKCE](oidc-browser-pkce.md)
- [OIDC JWT resource server](oidc-resource-server.md)
- [Project RBAC and access-decision audit](project-rbac-audit-foundation.md)
- [Owner-managed project memberships](owner-managed-project-memberships.md)
- [Isolated local OIDC staging](isolated-local-oidc-staging.md)
- [Real OIDC provider end-to-end verification](oidc-real-provider-e2e.md)
- [Local OIDC API quota verification](oidc-rate-limit-acceptance.md)
- [Real OIDC concurrent quota load](oidc-concurrent-load.md)

## API and gateway hardening

- [Distributed API rate limits](api-distributed-rate-limits.md)
- [API request body guard](api-request-body-guard.md)
- [API response hardening](api-response-hardening.md)
- [Gateway response protection](gateway-response-hardening.md)
- [Browser security headers](browser-security-headers.md)
- [HTTPS ingress reference](https-ingress-reference.md)
- [API observability foundation](api-observability-foundation.md)

## External academic providers

- [OpenAlex response hardening](openalex-response-hardening.md)
- [Crossref response hardening](crossref-response-hardening.md)
- [Provider bulkheads](academic-provider-bulkheads.md)
- [Provider circuit breakers](academic-provider-circuit-breakers.md)

## Load, memory and resilience measurements (synthetic)

- [Academic API load baseline](academic-load-baseline.md)
- [Loopback HTTP academic load](academic-loopback-http-load.md)
- [Repeated resilience cycles](academic-resilience-cycles.md)
- [Response allocation profile](academic-memory-profile.md)
- [Extended allocation diagnostics](academic-allocation-diagnostics.md)
- [Isolated API container resource profile](academic-container-resource-profile.md)
- [Disposable full-stack storage load](full-stack-storage-load.md)

## Supply chain and release

- [Supply-chain hardening](supply-chain-hardening.md)
- [Release candidate integrity](release-candidate-integrity.md)
- [Staging Terraform plan guard](staging-terraform-plan-guard.md)

## Backup and recovery (design and synthetic drills)

- [Backup architecture proposal](backup-architecture-proposal.md)
- [Provider selection ADR](production-provider-decision.md)
- [Backup/recovery operator runbook](backup-recovery-runbook.md)
- [Disposable PostgreSQL recovery drill](disposable-postgres-recovery-drill.md)
- [Recovery evidence health gate](backup-recovery-evidence-gate.md)
- [Recovery alarm decision contract](backup-recovery-alert-decision.md)
- [Alert lifecycle, deduplication and escalation](backup-alert-lifecycle.md)
- [Atomic alert journal and outbox](backup-alert-atomic-outbox.md)
- [Outbox delivery leases](backup-outbox-delivery-leases.md)
- [Alert delivery worker](backup-alert-delivery-worker.md)
- [Signed HTTPS webhook transport](backup-alert-signed-webhook.md)
- [Signed webhook receiver contract](backup-alert-signed-receiver.md)
- [Loopback HTTP alert acceptance harness](backup-alert-loopback-http.md)
