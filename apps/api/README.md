# EvidenceOS API

Python package for the EvidenceOS modular monolith. See the repository root `README.md` for local and Docker instructions.

## Capabilities and boundaries

The API provides OpenAlex search, Crossref DOI checks, PDF passage retrieval, consent-gated AI analysis, project persistence and membership authorization. Optional OIDC and Redis rate limiting are configured through environment settings. See [API overview](../../docs/api/README.md) and [architecture](../../docs/architecture/README.md).

Academic search additionally returns nullable publication_type, journal, volume, issue, first_page and last_page fields from OpenAlex, plus ordered author_details (display_name, optional source_id and ORCID). These identifiers are provider-reported, not verified identities. Bibliography downloads use academic search metadata entirely in the browser; no new API route or migration is required.

Run from this directory: `uv sync --locked`, `uv run ruff check .`, `uv run mypy`, and `uv run pytest --cov=evidenceos --cov-fail-under=80`. Dependencies are pinned by the committed `uv.lock`; after changing `pyproject.toml`, run `uv lock` and commit the updated lockfile. See [supply-chain hardening](../../docs/supply-chain-hardening.md). Do not use production or personal research databases for tests.

DOI verification additionally exposes source-reported `crossref_authors` only after a returned DOI and explicitly supplied title match; see [Crossref author enrichment](../../docs/crossref-author-enrichment.md).
