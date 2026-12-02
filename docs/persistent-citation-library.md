# Persistent citation library — persistence foundation

This increment introduces a project-scoped bibliographic identity snapshot, independent of PDF analyses and browser-local formatted drafts. It is not exposed by HTTP yet.

- The application use case calls the existing Crossref provider and strict title/DOI enrichment path. It does not accept a client-supplied verified flag or author list.
- The frozen domain entity retains DOI, title, publication year, structured source-reported authors, verification time and project ID. ORCID is provider-reported, not independently verified. Journal/volume/pages and formatted drafts are not persisted yet.
- Migration 0006 creates saved_citations with a composite project_id/doi primary key, cascading project foreign key and bounded year constraint.
- The PostgreSQL adapter uses atomic INSERT ON CONFLICT DO NOTHING. Duplicate saves return the original snapshot; no silent replacement. Every read and delete includes project ID. The caller owns commit/rollback. List reads are bounded to 100; a total collection quota and pagination remain pending.
- Tests cover server-side rejection, duplicate behavior, real PostgreSQL persistence and repository project scoping.

## Remaining gates

Wire the adapter into application composition and transaction handling, enforce existing project READ/WRITE permissions before provider calls, register cost/rate-limit and timeout policies, implement API schemas and tests for unauthorized/cross-project calls, and then integrate the frontend. Repository scoping alone is not authorization. Provider calls should happen before opening a write transaction in the eventual endpoint. The current browser-local collection remains unchanged. No production approval or full citation conformance is claimed.
