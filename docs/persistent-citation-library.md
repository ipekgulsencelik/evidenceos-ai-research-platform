# Persistent citation library — persistence foundation

This increment introduces a project-scoped bibliographic identity snapshot, independent of PDF analyses and browser-local formatted drafts. The backend REST API is now implemented; browser integration is implemented.

- The application use case calls the existing Crossref provider and strict title/DOI enrichment path. It does not accept a client-supplied verified flag or author list.
- The frozen domain entity retains DOI, title, publication year, structured source-reported authors, verification time and project ID. ORCID is provider-reported, not independently verified. Migration 0007 adds nullable Crossref-reported publication type, journal, volume, issue, raw page range and article number. Formatted drafts remain separate.
- Migration 0006 creates saved_citations with a composite project_id/doi primary key, cascading project foreign key and bounded year constraint.
- The PostgreSQL adapter uses atomic INSERT ON CONFLICT DO NOTHING. Duplicate saves return the original snapshot; no silent replacement. Every read and delete includes project ID. The caller owns commit/rollback. List reads and total collection size are bounded to 100 per project. A PostgreSQL project-row lock serializes inserts to enforce the quota. Pagination remains pending.
- Tests cover server-side rejection, duplicate behavior, real PostgreSQL persistence and repository project scoping.

## Backend REST API

Routes under `/api/v1/projects/{project_id}/citations`:

| Method | Permission | Contract |
| --- | --- | --- |
| GET | READ | List up to 100 snapshots; optional `limit` from 1 to 100 |
| POST | WRITE | Accept only DOI and expected title; verify through Crossref; return the stored snapshot |
| DELETE | WRITE | Accept DOI as a query parameter; return 204, or 404 for a missing citation |

All three routes use the existing authenticated route dependencies. POST also consumes the high-cost quota when rate limiting is enabled. The existing shared HTTP client timeout applies to Crossref. Verification is performed outside the write transaction. The existing operator bypass and project role policy are unchanged. Writes are covered by the existing access-decision audit, which records authorization decisions rather than operation success.

## Browser integration

The academic workspace includes a separate Persistent citation library panel. Choose an existing academic project, enter the DOI and exact title (or explicitly copy the last verified article), then verify and save. Reload, filter by title/DOI/author, or remove after confirmation. Switching projects remounts the panel and cancels outstanding list reads. Mutations already submitted may complete in their original project. The gateway validates project IDs, accepts only DOI/title input, checks returned project and DOI identity, preserves 204 and retry headers, and uses the standard 30-second backend timeout. Existing OIDC/CSRF and backend READ/WRITE controls remain authoritative. The library stores bibliographic identities, not formatted citation collections.

## Remaining gates

CI and browser acceptance, concurrent mutation and live OIDC/provider integration testing, browser download acceptance, and pagination if the project quota is expanded. No public production approval is claimed.

## Rich metadata policy

New snapshots retain bounded optional Crossref fields only when the provider reports the requested DOI and the strict title/author identity gate passes. Journal names are accepted only for `journal-article`; page strings and article numbers are stored separately without inferring a page range or guessing missing fields. Existing snapshots remain immutable with nullable new columns; duplicate saves do not backfill them. No external refresh or automatic provider calls occur during migration. A dedicated refresh/versioning workflow remains future work. Downgrading 0007 discards the six added columns.

## Persistent citation exports

Select 1–25 unique saved records in the current project and choose APA 7 or Vancouver TXT/HTML drafts, BibTeX or RIS. The browser uses existing formatting strategies and the shared 4 MiB download guard; no provider requests or server-side file storage. Styled export rejects the whole selection if any record lacks journal article metadata or a year, rather than silently omitting records. Legacy records can be exported as generic BibTeX/RIS. Raw page strings are retained (RIS SP); article numbers are preserved separately as notes in machine formats. Styled drafts prefer source pages when both locators exist and include a review warning. Vancouver uses selection order, APA approximate alphabetical order. HTML escapes provider content. Review outputs against source publications, citation style rules and importer behavior. External reference-manager and real Word acceptance remain pending.

Native Word draft export: APA 7 and Vancouver `.docx` for the persistent selection and temporary reference collection. Reuses citation spans and ordering, adds real italic runs, 0.5-inch hanging indent, double line spacing and native Vancouver numbering. The dependency-free bounded STORE ZIP contains only five static OOXML parts, escaped text, no external relationships, macros or personal document properties. 1–25 references and 4 MiB package limit; incomplete metadata is rejected. Automated ZIP/OOXML structure tests do not replace real Word/browser acceptance or full citation-style conformance.

## Synthetic browser acceptance and database concurrency

CI builds Next.js and starts an isolated loopback HTTP fixture and real Chromium. The fixture contains two synthetic projects and no external provider credentials. The scenario verifies rejected mismatched title, successful save, page reload, filtering, switching projects, all eight actual browser downloads, deletion and reload. Python's independent ZIP reader checks CRCs and parses all five XML parts of downloaded DOCX files, with basic formatting and external-relationship assertions. It does not validate the entire OOXML schema or open Microsoft Word. The separate real PostgreSQL integration suite races two insert transactions against a 99/100 project quota and checks duplicate behavior at capacity. This is synthetic browser coverage, not a live end-to-end Crossref/PostgreSQL/OIDC test.

To run the browser scenario on a development machine with Node, Python, and Chromium prerequisites, from `apps/web` run `npm ci` (which installs the locked `@playwright/test` devDependency), `npm run build`, `npx playwright install chromium`, then `npx playwright test --config playwright.citation.config.mjs`. The fixture uses ports 18101 and 13101; it refuses to reuse existing listeners. No existing project database is used. The DOCX check runs `python3` by default; set PYTHON to use another executable. Real Word/importer acceptance, real-provider citation acceptance and metadata refresh/versioning remain open.

## Metadata revision foundation (internal)

Migration 0008 assigns revision 1 to existing records and creates a project/DOI-scoped archive of superseded snapshots. Explicit refresh re-verifies DOI and the supplied exact title through the existing strict Crossref gate; unchanged metadata is a no-op. Changed metadata archives the entire previous snapshot and updates the current row in the same transaction, guarded by a row lock and comparison against the originally observed snapshot. The provider request occurs outside the database transaction. Up to 20 total versions are allowed (19 archived); exceeding the limit rejects a change rather than dropping history. Deleting a citation cascades to its history, and downgrade destroys archived versions while retaining current metadata. History lists superseded snapshots newest first. Duplicate saves remain immutable. The foundation was initially internal; the protected API increment is described below. Web proxy and UI integration are described in the browser revision controls section. PostgreSQL and domain tests must pass before merge.

## Protected metadata refresh and history API

`POST /api/v1/projects/{project_id}/citations/refresh` requires project WRITE, the high-cost rate-limit budget, and an explicit DOI, exact expected title, integer `expected_revision` (1–20), and timezone-aware `expected_verified_at` copied without truncation from the current citation response. The revision plus timestamp guards against stale updates, including deletion/recreation at revision 1. All citation responses now expose `revision`. The provider is contacted only after the route authorization and precondition check. Crossref verification remains strict; a no-op returns the existing snapshot, including the original timestamp. After provider I/O, the application checks WRITE again, locks the OIDC membership row in the write transaction, and records a privacy-minimized `citation.refresh` access decision with the authenticated actor and server request ID. Denials commit without mutation; permitted decisions commit with the refresh/no-op. The existing row-level citation lock protects archival and update. A stale snapshot or revision limit returns HTTP 409; invalid verification/input returns 422; unavailable or unauthorized records return 404. `GET /api/v1/projects/{project_id}/citations/history?doi=...` requires READ and returns at most 19 superseded snapshots, newest first; the current snapshot remains available from the normal list. Successful responses and conflicts are no-store. Existing audit events are authorization decisions, not a complete revision-event ledger. The subsequent web increment exposes the routes through the authenticated Next.js gateway and revision panel. Real OIDC and Crossref acceptance remains outstanding.

## Browser metadata revision controls

The authenticated same-origin Next.js gateway forwards refresh and history to the API with the existing server-side credential, CSRF boundary, 30-second standard timeout and no-store responses. Requests accept exactly four refresh fields and preserve the original verification timestamp, including microseconds. Response guards reject unexpected project/DOI identities, missing revision information, invalid revision transitions, and noncontiguous or oversized archived histories. Legacy records without a revision remain readable/exportable but do not expose refresh controls. In the persistent library, Manage metadata revisions opens an explicit exact-title refresh form and an on-demand history request. The current revision and verification timestamp are displayed. Historical display fields are compared against the current snapshot, not reconstructed as claims. A successful change replaces the current library entry; export uses the current snapshot. A no-op retains the revision. HTTP 409 asks the user to reload; no automatic retry or silent overwrite. History is reset on a new snapshot or project, and pending history reads are aborted on unmount. The existing backend remains the authority for READ/WRITE; UI controls are not a permission grant. The synthetic Chromium test now exercises refresh, archived volume comparison, no-op, stale conflict, project isolation and the existing eight downloads. Actual OIDC/Crossref integration and real Word/importer acceptance are still separate gates.

## Live-provider acceptance gate

The guarded OIDC staging workflow now has an optional public DOI citation extension. It checks the authenticated gateway, viewer READ/WRITE separation, CSRF, stale preconditions, explicit Chromium refresh, archive/no-op consistency, access revocation and scoped deletion. See [OIDC real-provider E2E](oidc-real-provider-e2e.md) for the separate opt-in and required configuration. This is an acceptance scenario, not proof that a real provider run has occurred.
