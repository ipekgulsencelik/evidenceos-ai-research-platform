# Architecture overview

EvidenceOS is a modular monolith with ports and adapters:

`presentation -> application -> domain <- infrastructure`

The application layer consumes domain abstractions. Infrastructure implements database, document and provider adapters; the FastAPI composition root wires dependencies. An AST-based architecture test prevents selected outward imports from inner layers. It does not prove every SOLID or dependency-boundary property.

## Implemented modules

- Research projects, project memberships and access-decision audit records.
- OpenAlex search and Crossref bibliographic metadata comparison.
- Browser-local bibliography formatting and download: pure TypeScript formatter separated from the React component, consuming additive academic API metadata fields mapped from the OpenAlex adapter. No additional backend requests, persistence or AI calls.
- PDF text passage retrieval and consent-gated Groq evidence/literature analysis.
- Research library, gap comparison, methodology and human-reviewed quality workflows.
- OIDC resource-server validation and Next.js browser BFF with PKCE, Redis session registry, project RBAC and authenticated rate limits.

PostgreSQL persistence uses SQLAlchemy, Alembic and Unit of Work boundaries. Local Docker Compose separates API, web, database and Redis services. Legal research remains future work.

## Trust and deployment boundaries

A source quotation match establishes text presence, not scientific validity. PDF-derived AI analysis requires human review. Local single-operator modes are not production multi-tenant authorization.

The repository has local/synthetic ingress, recovery and release checks, but real managed infrastructure, public TLS, live monitoring, recovery evidence, supply-chain attestations and independent security approval remain outstanding. See [production readiness](../production-readiness.md) and [ADR-0001](../adr/0001-modular-monolith.md).

See the [five-phase master roadmap](../roadmap.md) and [bibliography export design](../bibliography-export.md).

The bibliography export orchestration normalizes and deduplicates records once, then selects a typed format strategy from a registry. RIS and BibTeX serializers are independent functions; the React component does not implement serialization. Author identity metadata remains distinct from verified author name components.

Crossref author enrichment reuses the citation metadata provider port. The adapter validates the returned DOI and parses ordered names; the application use case gates their exposure on strict title consistency. The API serializes the result separately from the existing fuzzy DOI verification status.

The journal citation draft module is a pure TypeScript formatter with its own typed style registry. It gates formatting on consistent DOI/title and structured authors, independent of RIS/BibTeX. The browser panel consumes the explicitly selected work and last verification response; no new provider or persistence adapter is introduced.

Text exports separate pure artifact preparation (`citation-download.ts`) from browser delivery (`browser-download.ts`). Both bibliography and journal draft panels use the same bounded UTF-8 contract and object URL cleanup adapter; there is no new backend dependency.

The pure citation collection module validates each candidate with both journal draft strategies, returns immutable add/remove results, and separates style-specific draft ordering from browser delivery. React owns session-only state; the shared download artifact boundary enforces the byte ceiling.

Journal formatters produce typed semantic text spans; plain-text references are derived from the same spans. Collection entries preserve spans for each style. React renders text nodes; the independent HTML artifact renderer escapes all dynamic content and reuses the bounded UTF-8 download adapter.

The saved citation identity foundation separates domain entity, repository port, server-side verification use case and PostgreSQL adapter. See [persistence foundation](../persistent-citation-library.md). HTTP authorization/composition and frontend integration are not yet implemented.
