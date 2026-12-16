# EvidenceOS master development roadmap

The five phases below define the product scope. Security, SOLID, Clean Architecture and automated quality checks apply throughout. Status describes repository capabilities, not production approval or a measured percentage.

## Phase 1 — Foundation and academic search

**Deliverable:** A working web application that searches real papers and displays source-backed metadata.

Implemented: repository, modular architecture, FastAPI, Next.js, PostgreSQL, OpenAlex, Crossref DOI comparison, local/OIDC identity and project memberships, baseline automated tests.

Remaining: account lifecycle and administrative acceptance criteria; end-to-end acceptance of the academic discovery workflow.

## Phase 2 — Academic research intelligence

**Deliverable:** A usable thesis research assistant with source-grounded PDF analysis, literature matrix, findings comparison, claim assessment and citation export.

Implemented: PDF passage retrieval, consent-gated literature extraction, review matrix, research workspace and library, CSV export, source-limited methodology and quality review previews.

Implemented: browser-local RIS/BibTeX partial metadata export (PR #58). Implemented: nullable publication type, journal, volume, issue and page metadata (PR #59). Current increment: ordered source-reported author identity records and typed citation strategy registry. Current increment: Crossref structured author response gated by returned DOI and strict title consistency. Current increment: journal-only APA 7/Vancouver plain-text draft preview using strictly matched structured authors. Current increment: single-reference TXT download with review notes and shared bounded download adapter. Current increment: session-only bounded APA/Vancouver reference-list draft collection and TXT export. Current increment: semantic reference spans and static escaped HTML single/batch drafts. Current increment: server-verified project citation persistence and authenticated REST API (migration 0006); browser integration added; end-to-end acceptance remains pending. Remaining: full style conformance, word-processor and browser acceptance, reference-manager import tests, OCR/hybrid retrieval where justified, scientifically evaluated claim support and reproducible research workflow acceptance. A matching quotation is not proof of a scientific claim.

[PDF intelligence](pdf-document-intelligence.md) · [Literature intelligence](scientific-literature-intelligence.md) · [Bibliography export](bibliography-export.md).

## Phase 3 — Legal research

**Deliverable:** One platform with academic and legal research modes.

Planned: permission-compliant legislation and judgment sources, legal citation checks, article analysis, judgment comparison, temporal version tracking and source-backed legal reports. No live legal research module is claimed.

Acceptance: verified source permissions, jurisdiction and effective-date provenance, historical version tests, citation accuracy and human review boundaries.

## Phase 4 — Advanced AI intelligence

**Deliverable:** Multi-agent research workflows, knowledge graph, research-gap suggestions and detailed evidence maps.

Existing precursor: source-limited semantic gap comparison. Planned: orchestration, graph provenance, evidence mapping, retrieval and evaluation. Acceptance requires measurable quality, traceable source references, bounded execution, cost controls and human review of tentative gaps.

## Phase 5 — Enterprise production hardening

**Deliverable:** A release evaluated against measurable pre-production acceptance criteria.

Existing: OIDC/PKCE, project RBAC, access audit foundation, Redis rate limits, browser protections, request body guard, local ingress and synthetic recovery checks, CI quality gates and offline release preflight. Merged increments: locked Python installs (PR #61), explicit permissions and cost quotas (PRs #62/#64), bounded JWKS outage tolerance (PR #63), encrypted server-side token refresh and opt-in offline access/revocation/consent (PRs #65–67), per-route backend timeouts and isolated resource-capped PDF parsing (PRs #68–69), immutable CI action and image pins with the documented staging Keycloak exception, reviewed dependency updates and matching CI/image uv versions (PRs #71/#75/#77/#79).

Remaining: SBOM and signed provenance, Python and image vulnerability scanning, real isolated staging, secret management, tenant isolation verification, encrypted managed backup/PITR, monitoring, resilience/load tests, independent security review and release approval.

The detailed [production readiness checklist](production-readiness.md) and [supply-chain hardening gates](supply-chain-hardening.md) govern release decisions. Never infer public production readiness from local tests.

## Documentation policy

Update root README, affected module guides, API/architecture notes and this roadmap when functionality or scope changes. Record CI evidence with exact commit and run ID in [VERIFICATION.md](../VERIFICATION.md). Distinguish implementation from verification, previews from validated features, and planned work from completed work.

Persistent citation library increment: nullable rich Crossref metadata via migration 0007; existing snapshots preserved. Persistent styled export and explicit metadata refresh remain outstanding.

Persistent citation export: explicitly select up to 25 saved project records for APA 7/Vancouver TXT or HTML drafts, BibTeX or RIS. Existing formatter strategies and bounded downloads are reused. Incomplete records are rejected for styled export rather than silently omitted; generic machine exports remain available. Actual browser downloads and reference-manager import acceptance remain pending.

Native Word draft export: APA 7 and Vancouver `.docx` for the persistent selection and temporary reference collection. Reuses citation spans and ordering, adds real italic runs, 0.5-inch hanging indent, double line spacing and native Vancouver numbering. The dependency-free bounded STORE ZIP contains only five static OOXML parts, escaped text, no external relationships, macros or personal document properties. 1–25 references and 4 MiB package limit; incomplete metadata is rejected. Automated ZIP/OOXML structure tests do not replace real Word/browser acceptance or full citation-style conformance.

Citation acceptance increment: synthetic browser workflow and all eight downloads, independent DOCX ZIP/XML checks and real PostgreSQL concurrent quota regression added to CI. Live Crossref + OIDC + PostgreSQL acceptance, real Word/importers, metadata refresh/versioning and independent production approval remain outstanding.

Citation versioning foundation: migration 0008, immutable superseded snapshots, bounded 20-version retention, explicit strict verification, no-op refresh and stale-write rejection. Internal use cases only; protected refresh/history API, UI, audit integration and real-provider acceptance remain open.

Citation revision API increment: WRITE + high-cost refresh, READ history, exact revision/timestamp preconditions, typed 409 conflicts, transaction-scoped membership recheck, audit decisions and API/PostgreSQL regressions. Web proxy, revision comparison UI and live provider acceptance remain outstanding.

Citation revision web increment: guarded Next.js refresh/history gateway, exact timestamp preservation, explicit refresh form, on-demand archived field comparisons, conflict handling, and expanded synthetic Chromium acceptance. Real-provider OIDC/Crossref acceptance and independent Word/importer checks remain pending.

Citation production-hardening increment: gated optional OIDC/Crossref browser acceptance with public DOI, explicit staging confirmation, RBAC/CSRF/stale revision checks, refresh/archive consistency and scoped cleanup. Actual staging execution remains required; no production approval implied.

Academic search hardening increment: shared bounded OpenAlex transport, result and metadata work limits, canonical work links and deterministic failure tests. No change to domain provider interfaces; live acceptance and measured load tests remain pending.

Gateway resource protection increment: bounded backend JSON streaming, framing and UTF-8 checks, generic failure handling and regression tests. Direct FastAPI allocation bounds and third-party logging remain separate work.

Runtime logging hardening increment: fixed-schema diagnostic formatter, explicit default Uvicorn log configuration, suppressed HTTP client INFO and access logs, secret-bearing exception regression tests. Other processes and staging log collection remain separate acceptance gates.

Direct API response hardening increment: finite ASGI response buffering, byte/frame budgets, atomic rejection and request correlation. Serialization allocations, concurrency and measured capacity remain separate gates.

Provider fault-tolerance increment: independent process-local academic circuit breakers, typed temporary 503 with Retry-After, generation-safe recovery and deterministic acceptance tests. Distributed state, bulkheads, live outage drills and load metrics remain open.

Academic provider concurrency hardening increment: independent fail-fast bulkheads, cancellation-safe release, explicit overload 503 and deterministic concurrent ASGI acceptance tests. Production capacity and distributed admission remain unverified.

Synthetic load measurement increment: finite OpenAlex ASGI scenarios at concurrency 2 and 12, machine-readable CI measurements, structural admission checks and no timing-dependent SLO gate. Deployment-level stress, memory and sustained-load testing remain open.

Repeated resilience increment: deterministic saturation and recovery across 20 cycles in CI, optional bounded 200-cycle run, and Python allocation checkpoints. Extended soak evidence and representative network/container load remain required.

Real HTTP benchmark increment: bounded Uvicorn loopback traffic in the built API image, authenticated normal load, deterministic burst rejection and independent Crossref access. Actual deployment-level network, storage and identity workloads remain open.

Full-stack storage load increment: isolated Compose network, migrated disposable PostgreSQL, Redis admission quota, authenticated Next.js project create/list workload, and exact 429 propagation checks. OIDC and representative deployment-level workload remain open.

Python supply-chain audit increment: a dedicated CI job checks the locked Linux/Python 3.12 runtime environment with strict pip-audit. The Python audit passed on main; branch ruleset activation, artifact SBOMs and provenance remain separate acceptance gates. See [supply-chain hardening](supply-chain-hardening.md).

Container supply-chain audit increment: Trivy scans both locally built application images in the existing Docker CI job, with HIGH/CRITICAL findings (including unfixed findings) blocking success. The pinned Alpine candidate passed both scans with zero HIGH/CRITICAL findings in run 49858275391; PR #140 was integrated into #138. Integration run 49859080468 passed and #138 merged into main. Registry-bound SBOMs, signing and provenance remain separate gates.

Local image SBOM increment: generate CycloneDX inventories after successful image scans, validate basic structure and expected packages, and upload them with commit/local image ID/file hash metadata. Actual CI artifact verification, registry manifest binding, full schema validation and signed attestations remain open.

Local SBOM signing increment: a main-only OIDC Cosign job signs the manifest after all CI gates pass and verifies exact workflow identity, issuer and commit. PRs test the offline integrity contract without signing credentials. Live main signing verification, registry image signing, provenance and branch governance remain open.

Registry candidate increment: opt-in protected-main CI exports tested images, binds registry manifest digests to signed local inventory config IDs, signs registry digests and generates/verifies SLSA v1 provenance. Branch governance, real registry acceptance, registry-bound SBOM attestations and production approval remain open.
