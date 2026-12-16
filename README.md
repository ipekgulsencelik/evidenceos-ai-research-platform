# EvidenceOS — Research Intelligence Platform

**English** · [Türkçe](README.tr.md)

EvidenceOS is a source-grounded academic research assistant: OpenAlex search, Crossref DOI checking, PDF passage retrieval and literature analysis, persistent research projects, and optional, consent-gated AI-assisted reviews. Every AI-assisted output is tied to exact quotations from the source PDF and is meant for human verification.

> [!WARNING]
> This is an **early-stage MVP, not an approved production service**. Do not publish the web or API service to the internet, and do not process sensitive customer or patient-identifiable data. See [Security and operational limits](#security-and-operational-limits).

**Contents:** [Features](#features) · [Quick start](#quick-start) · [Security modes](#security-modes) · [Architecture](#architecture) · [Development](#development) · [Security and operational limits](#security-and-operational-limits) · [Roadmap](#roadmap) · [Documentation](#documentation)

## Features

Features marked **AI** send selected source quotations (never PDF binaries) to Groq, and only after explicit consent in the UI. Everything else runs locally against the API and its database.

### Academic discovery

| Feature | What it does | Details |
| --- | --- | --- |
| Literature search | OpenAlex search, up to 25 results with author, year, DOI and source metadata | — |
| DOI check | Compares Crossref metadata and reports verified, mismatch or unverified states; strict DOI/title consistency enables [structured author enrichment](docs/crossref-author-enrichment.md) | [below](#doi-verification-means-metadata-only) |
| Metadata matrix | Comparison table of search results (title, authors, year, DOI, source) with formula-safe CSV export. Metadata only: no study results or methods | [evidence-review](docs/evidence-review.md) |
| Bibliography export | Browser-local RIS and BibTeX export of current results, de-duplicated; includes available journal, type, volume, issue and page metadata. Ordered source-reported author IDs and ORCID values are available in the search API. Includes a separate journal-only APA 7/Vancouver plain-text draft preview and single-reference and session-only collection TXT/HTML downloads with review notes after matching DOI verification. Records may be incomplete and are not verified citations | [bibliography-export](docs/bibliography-export.md) |

### PDF and literature analysis

| Feature | What it does | AI | Details |
| --- | --- | --- | --- |
| PDF passage retrieval | Imports a selectable-text PDF (max 8 MiB, 30 pages) and finds page-grounded candidate excerpts by keyword overlap. No OCR, no stored PDFs | — | [pdf-document-intelligence](docs/pdf-document-intelligence.md) |
| Evidence assessment | Rates 1–3 passages (pasted, or selected from a PDF) as preliminary *supports*, *contradicts* or *insufficient* for a claim. A judgment without a verbatim quote from the supplied text is downgraded to *insufficient* | AI | [evidence-review](docs/evidence-review.md) |
| Literature extraction | Extracts research aim, design, participants, instruments, findings and limitations; every field needs an exact quote from a selected page. Compare up to five documents, export CSV | AI | [scientific-literature-intelligence](docs/scientific-literature-intelligence.md) |
| Review matrix | Search and filter the extraction matrix, quote-status explanations, separate reviewer annotations, safe CSV export. Unverifiable model quotes are never shown as evidence | — | [literature-review-quality](docs/literature-review-quality.md) |

### Research projects (PostgreSQL)

| Feature | What it does | AI | Details |
| --- | --- | --- | --- |
| Research workspace | Persists server-generated literature analyses and append-only reviewer revisions per project. PDF binaries are not saved | — | [research-workspace](docs/research-workspace.md) |
| Research library | Search the newest 100 saved analyses, tags and reading status; compare 2–10 PDFs by source-quoted fields. "Gaps" are manual verification candidates, not claims that evidence is missing | — | [research-library-gap-analysis](docs/research-library-gap-analysis.md) |
| Semantic gap comparison *(preview)* | Compares populations, designs, scales and findings across 2–10 saved PDFs; every source reference is checked server-side; findings are tentative | AI | [semantic-research-gap-intelligence](docs/semantic-research-gap-intelligence.md) |
| Methodology review *(preview)* | Seven methodology reporting dimensions for one saved record; unsupported facets are marked *not assessable*. Not quality scoring | AI | [research-methodology-intelligence](docs/research-methodology-intelligence.md) |
| Quality and bias checklist *(preview)* | Seven-item source-coverage and possible-concern checklist with self-attested reviewer judgments stored as append-only revisions. **Not a validated risk-of-bias tool** | — | [research-quality-bias-intelligence](docs/research-quality-bias-intelligence.md) |
| Project members | Owner-only membership management (editor, reviewer, viewer) with audited changes; owners cannot be promoted or demoted here | — | [owner-managed-project-memberships](docs/owner-managed-project-memberships.md) |

#### DOI verification means metadata only

A `verified` DOI status means Crossref has matching bibliographic metadata, **not** that a paper's claims are valid. `not_found_in_crossref` does not rule out another DOI registration agency. Likewise, a matching quotation anywhere in EvidenceOS is not proof of a scientific claim.

## Quick start

Requires Docker with Compose. From the repository root:

**Windows (PowerShell)**

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

**macOS / Linux**

```bash
cp -n .env.example .env
```

Then set `EVIDENCEOS_OPENALEX_API_KEY` in `.env` (get a key at https://openalex.org/settings/api) and start the stack:

```bash
docker compose up --build -d
```

| Service | URL |
| --- | --- |
| Research UI | http://localhost:3001 |
| API docs (Swagger) | http://localhost:8001/docs |
| API liveness | http://localhost:8001/api/v1/health/live |

- Database migrations run automatically on start. PostgreSQL is not exposed to the host, and all published ports bind to `127.0.0.1`.
- If a port is taken, set `EVIDENCEOS_WEB_HOST_PORT` or `EVIDENCEOS_API_HOST_PORT` in `.env`, then run `docker compose up -d --force-recreate web api`. Inside Docker the API always listens on 8000 and the web app on 3000.
- AI features need `EVIDENCEOS_GROQ_API_KEY`; without it they return 503 and everything else keeps working.

> [!IMPORTANT]
> Never commit `.env`, and do not overwrite an existing `.env` that holds your working keys. Do not run `docker compose down -v` unless you intend to delete the database volume.

## Security modes

Set `EVIDENCEOS_SECURITY_MODE` in `.env`:

| Mode | Who can use it | Authentication | Guide |
| --- | --- | --- | --- |
| `local` (default) | One operator on localhost | **None** | — |
| `service_token` | One operator on localhost | HTTP Basic on the web UI; a service bearer token between web and API. Not user sign-in or per-user isolation | [security-foundation](docs/security-foundation.md) |
| `oidc` | Multiple users | OIDC Authorization Code + PKCE sign-in, project-scoped RBAC (owner, editor, reviewer, viewer) and an access-decision audit log | [oidc-browser-pkce](docs/oidc-browser-pkce.md), [oidc-resource-server](docs/oidc-resource-server.md), [project-rbac-audit-foundation](docs/project-rbac-audit-foundation.md) |

Configuration fails closed: `production` refuses `local` mode and requires distributed rate limiting, and `service_token` refuses to start without a token of at least 32 characters. Health probes stay unauthenticated in every mode.

In `oidc` mode:
- The API verifies RS256 JWT access tokens (issuer, audience, expiry) against a pinned HTTPS JWKS endpoint and uses the verified subject for project RBAC. Unauthorized project IDs return 404.
- The Next.js server acts as a backend-for-frontend: the browser cookie carries only an encrypted session ID. Access and refresh tokens stay encrypted server-side in Redis and are refreshed there; sessions end after 30 minutes idle or 8 hours in total (configurable). Logout revokes the session centrally across replicas.
- Authenticated API requests share Redis-backed per-user quotas, with a tighter quota for expensive AI and PDF operations ([rate limits](docs/api-distributed-rate-limits.md)).
- Existing projects without an owner are **not** claimed by new users.

For testing with real sign-ins, an isolated Keycloak stack ([isolated-local-oidc-staging](docs/isolated-local-oidc-staging.md)) and a guarded Playwright workflow ([oidc-real-provider-e2e](docs/oidc-real-provider-e2e.md)) are included. Regular PR CI does **not** run against a live identity provider.

## Architecture

```
apps/
  api/   FastAPI · Python 3.12 · SQLAlchemy · Alembic · uv
  web/   Next.js 16 (App Router) · React 19 · TypeScript · Tailwind CSS 4
docs/    feature, security and operations guides
deploy/  example policies for backup, release and ingress (not deployable)
scripts/ local checks, staging helpers and synthetic operational drills
```

- **API:** Clean Architecture, `domain ← application ← presentation`, with infrastructure adapters implementing domain ports and composition at the API edge. Layer boundaries are enforced by `tests/test_architecture.py`. See [architecture](docs/architecture/README.md) and the [API guide](docs/api/README.md).
- **Web:** The browser only calls same-origin Next.js route handlers, which proxy to FastAPI. Browser code never sees API credentials or the internal API hostname. For local Next.js development set `BACKEND_API_URL` **server-side only** (Docker sets `http://api:8000`). See [`apps/web/README.md`](apps/web/README.md).

### Selected API endpoints

| Method | Route | Function |
| --- | --- | --- |
| GET | `/api/v1/health/live` | Process liveness (unauthenticated) |
| GET | `/api/v1/health/ready` | Database readiness (unauthenticated) |
| POST | `/api/v1/projects` | Create a project |
| GET | `/api/v1/projects/{id}` | Read a project |
| GET | `/api/v1/academic/works?query=...&limit=10` | OpenAlex metadata search |
| POST | `/api/v1/academic/citations/verify` | Crossref DOI metadata comparison |

The full, current list is in Swagger at `/docs` (disabled when `EVIDENCEOS_APP_ENV=production`).

## Development

Run the same checks as CI:

```bash
sh scripts/check.sh         # API: uv sync --locked, ruff, ruff format, strict mypy, pytest (≥80% coverage)
```

```bash
cd apps/web && npm ci && npm run check   # web: TypeScript and unit tests
```

On Windows use `scripts/check.ps1` for the API checks.

- **Reproducible installs:** Python dependencies are locked in `apps/api/uv.lock` and installed with `uv sync --locked`; web dependencies are locked in `apps/web/package-lock.json` and installed with `npm ci`.
- **CI** (GitHub Actions) runs backend lint, strict typing and coverage, PostgreSQL and Redis integration, web TypeScript, tests and build, `npm audit`, a strict Python runtime dependency audit, container builds, HIGH/CRITICAL image vulnerability gates, CycloneDX image inventories, main-only keyless SBOM manifest signing and synthetic operational checks; optional protected-main candidate publishing, registry signing and provenance (manual only; first attempt denied by GHCR; second API push returned an index rejected by binding; single-platform push passed but config identity mismatch blocked publication; signed config digest correction pending verification; signing/provenance not yet verified). See the [verified baseline](VERIFICATION.md) and [supply-chain gates](docs/supply-chain-hardening.md).
- **Migrations** are additive Alembic revisions in `apps/api/migrations`; Docker Compose applies them before the API starts.

## Security and operational limits

Implemented: OIDC sign-in, project-level RBAC with audit records, central session revocation, defensive browser headers (nonce CSP, HSTS), request-body limits and authenticated Redis API quotas.

**Not yet in place**, so do not deploy publicly:
- public HTTPS ingress (only a [loopback reference](docs/https-ingress-reference.md) exists)
- anonymous, login and connection-level abuse controls
- production identity-provider operations and secrets management
- centralized monitoring
- representative managed backup and restore verification (only [synthetic drills](docs/backup-recovery-runbook.md) exist)
- independent security review and deployment approval

Known boundary: logout revokes the browser session and its stored refresh token, but an independently stolen JWT access token remains valid at the API until it expires.

OpenAlex, Crossref and Groq are external services with their own terms. The explicit go/no-go gate is in [production readiness](docs/production-readiness.md).

## Roadmap

| Phase | Scope | Status |
| --- | --- | --- |
| 1 | Foundation and academic search | Largely implemented; account lifecycle gaps remain |
| 2 | Academic research intelligence | Usable MVP; bibliography export and scientific validation in progress |
| 3 | Legal research | Planned |
| 4 | Advanced AI intelligence | Preliminary research-gap analysis; agents and knowledge graph planned |
| 5 | Enterprise production hardening | Local security and operational foundations; production gates open |

Deliverables and acceptance criteria: [master roadmap](docs/roadmap.md).

## Documentation

The full topic index of every guide is in [`docs/README.md`](docs/README.md).

- **Features:** [PDF intelligence](docs/pdf-document-intelligence.md) · [evidence review](docs/evidence-review.md) · [literature intelligence](docs/scientific-literature-intelligence.md) · [review quality](docs/literature-review-quality.md) · [workspace](docs/research-workspace.md) · [library and gaps](docs/research-library-gap-analysis.md) · [semantic gaps](docs/semantic-research-gap-intelligence.md) · [methodology](docs/research-methodology-intelligence.md) · [quality and bias](docs/research-quality-bias-intelligence.md) · [bibliography export](docs/bibliography-export.md)
- **Identity and access:** [security modes](docs/security-foundation.md) · [OIDC browser login](docs/oidc-browser-pkce.md) · [OIDC resource server](docs/oidc-resource-server.md) · [RBAC and audit](docs/project-rbac-audit-foundation.md) · [project members](docs/owner-managed-project-memberships.md) · [local OIDC staging](docs/isolated-local-oidc-staging.md) · [real-provider E2E](docs/oidc-real-provider-e2e.md) · [rate-limit acceptance](docs/oidc-rate-limit-acceptance.md)
- **API hardening:** [rate limits](docs/api-distributed-rate-limits.md) · [request body guard](docs/api-request-body-guard.md) · [observability](docs/api-observability-foundation.md) · [browser security headers](docs/browser-security-headers.md) · [HTTPS ingress reference](docs/https-ingress-reference.md)
- **Operations (design and synthetic checks only):** [production readiness](docs/production-readiness.md) · [supply chain](docs/supply-chain-hardening.md) · [release candidate integrity](docs/release-candidate-integrity.md) · [backup architecture](docs/backup-architecture-proposal.md) · [recovery runbook](docs/backup-recovery-runbook.md) · [recovery drill](docs/disposable-postgres-recovery-drill.md) · [provider decision](docs/production-provider-decision.md)
- **Design records:** [architecture](docs/architecture/README.md) · [ADR 0001: modular monolith](docs/adr/0001-modular-monolith.md) · [verification baseline](VERIFICATION.md)

Persistent citation library: [server-verified project citation snapshots](docs/persistent-citation-library.md) with project-scoped REST API; browser panel for saved identities, title/DOI/author filtering, and confirmed removal.

Persistent citation library metadata (migration 0007): new source-matched Crossref snapshots retain publication type, journal, volume, issue, pages and article number when provided. Existing snapshots are unchanged; persistent styled export is pending.

Persistent citation export: explicitly select up to 25 saved project records for APA 7/Vancouver TXT or HTML drafts, BibTeX or RIS. Existing formatter strategies and bounded downloads are reused. Incomplete records are rejected for styled export rather than silently omitted; generic machine exports remain available. Actual browser downloads and reference-manager import acceptance remain pending.

Native Word draft export: APA 7 and Vancouver `.docx` for the persistent selection and temporary reference collection. Reuses citation spans and ordering, adds real italic runs, 0.5-inch hanging indent, double line spacing and native Vancouver numbering. The dependency-free bounded STORE ZIP contains only five static OOXML parts, escaped text, no external relationships, macros or personal document properties. 1–25 references and 4 MiB package limit; incomplete metadata is rejected. Automated ZIP/OOXML structure tests do not replace real Word/browser acceptance or full citation-style conformance.

Citation library acceptance gate: actual Chromium downloads against a synthetic loopback HTTP backend, independent Python ZIP/XML checks, and a real PostgreSQL concurrent quota regression in CI. These do not certify real Word, Crossref/OIDC end-to-end or public deployment readiness.

Citation metadata revision API: protected refresh and history endpoints, explicit revision/timestamp preconditions, atomic archive, permission recheck and access-decision audit. Web proxy and UI integration are separate next steps; CI and real-provider acceptance required.

The persistent citation library includes a web metadata revision panel, explicit refresh and archived field comparisons via the authenticated same-origin gateway. Revision conflicts require reload; current snapshots remain the source of exports. Live-provider and Word/importer acceptance are separate gates.

Optional live citation acceptance is available in the guarded OIDC disposable-staging workflow (separate public DOI/title configuration and explicit opt-in). See [OIDC staging acceptance](docs/oidc-real-provider-e2e.md); ordinary CI is not a live provider result.

Academic providers use bounded streaming JSON transport with a configurable network deadline: Crossref 2 MiB, OpenAlex 4 MiB. See [OpenAlex response hardening](docs/openalex-response-hardening.md) and [Crossref response hardening](docs/crossref-response-hardening.md). Live-provider compatibility remains a separate acceptance gate.

The Next.js backend gateway enforces bounded JSON consumption (16 MiB and 65,536 chunks). See [gateway response hardening](docs/gateway-response-hardening.md) for scope and deployment limits.

The default API container uses privacy-minimized runtime diagnostics with fixed component/severity fields and no raw messages or tracebacks. See [API observability](docs/api-observability-foundation.md) for scope and limitations.

The FastAPI finite-response egress guard enforces a 16 MiB byte limit before forwarding response headers. See [API response hardening](docs/api-response-hardening.md) for allocation, streaming and mutation limitations.

OpenAlex and Crossref use independent process-local circuit breakers (3 consecutive failures, 30-second cooldown, one half-open probe). See [academic provider resilience](docs/academic-provider-circuit-breakers.md) for behavior and boundaries.

OpenAlex and Crossref additionally use independent fail-fast bulkheads (four in-flight calls per provider per API process). See [academic provider bulkheads](docs/academic-provider-bulkheads.md) for admission semantics and scope.

A bounded synthetic academic load baseline reports ASGI search latency percentiles, successful and total throughput, CPU time and bulkhead overload behavior without real provider traffic. See [academic load baseline](docs/academic-load-baseline.md).

Repeated synthetic academic resilience cycles exercise overload, provider outage and recovery, with traced Python allocation checkpoints. See [resilience cycles](docs/academic-resilience-cycles.md) for the default CI and opt-in extended scenarios.

The isolated real HTTP/1.1 load benchmark exercises Uvicorn, service-token authentication and academic capacity protection over container loopback with synthetic providers. See [loopback HTTP load](docs/academic-loopback-http-load.md).

The disposable [full-stack storage load benchmark](docs/full-stack-storage-load.md) exercises built Next.js and API images, real PostgreSQL writes and reads, and Redis quota enforcement through the BFF without external provider traffic.
