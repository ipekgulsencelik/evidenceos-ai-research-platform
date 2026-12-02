# API v1 overview

- `GET /api/v1/health/live` returns `200` when the process is alive.
- `GET /api/v1/health/ready` issues `SELECT 1`; returns `200` on success or `503` if database unavailable.
- `POST /api/v1/projects` accepts `{ "title": "...", "domain": "academic" | "legal" }`; returns `201`.
- `GET /api/v1/projects/{uuid}` returns `200` or `404`.

Every response dispatched through middleware receives `X-Request-ID`.
Request ID is server generated; incoming untrusted request IDs are ignored.

## Academic research and security

- `GET /api/v1/academic/works` searches OpenAlex (query, limit 1–25).
- `POST /api/v1/academic/citations/verify` checks DOI metadata against Crossref.
- PDF, evidence, literature, library, methodology, quality and membership routes are available through the local development OpenAPI documentation at http://localhost:8001/docs.

Research routes support optional service-token or OIDC authentication; project routes enforce project-scoped permissions in OIDC mode. Health probes are public. Redis authenticated rate limiting is configurable. Default local mode remains unprotected and is not production-approved.

Academic search responses include nullable publication_type, journal, volume, issue, first_page and last_page fields. The additive author_details array preserves ordered display names and optional OpenAlex author IDs and ORCID values; these are provider-reported, not validated identities or given/family names. Existing field names remain unchanged. RIS/BibTeX export is browser-local and introduces no API endpoint. See [bibliography export](../bibliography-export.md), [OIDC](../oidc-resource-server.md) and [production readiness](../production-readiness.md). Bind development ports to localhost and never test with sensitive real-user data.

The DOI verification response includes an additive `crossref_authors` array, gated on returned DOI and strict expected-title consistency. See [Crossref author enrichment](../crossref-author-enrichment.md).
