# Bibliography export

Academic search results can be exported locally in the browser as RIS or BibTeX. Up to 25 current search records are supported. Duplicate normalized DOI or source IDs are removed. Missing fields are omitted; author display names are preserved, not split into assumed surnames. RIS JOUR and BibTeX article are used only when OpenAlex reports article type and a journal source. Otherwise generic records are used. No AI, new API calls or server persistence is involved.

The export is partial metadata, not a verified citation or scientific evidence. Journal, volume, issue and pages are included when available from OpenAlex; missing fields are omitted. Ordered author_details preserve provider-reported display names, author IDs and ORCID values. Verified given/family name components are not available; exports continue to use display names. APA 7 and Vancouver formatting and actual reference-manager import acceptance tests remain future work. Review imported records before use. Unit tests cover formatting, escaping, duplicates, missing metadata and record limits.

## Usage

1. Search for papers on the Academic Research page.
2. Choose BibTeX or RIS in Export bibliography.
3. Select Download current results and review the file before importing it into a reference manager.

## Implementation and testing

- `apps/web/src/lib/bibliography.ts`: pure formatting, normalization, escaping and deduplication.
- `apps/web/src/components/bibliography-export.tsx`: browser download and accessible error state.
- `apps/web/src/lib/bibliography.test.ts`: regression tests, included by `npm run check`.

The initial export was merged in PR #58. The metadata expansion requires its own CI acceptance. No live reference-manager acceptance test has been recorded.

## Formatter strategy registry

Normalization and deduplication run once before dispatch to the typed RIS or BibTeX strategy. Unsupported keys are rejected, including inherited object properties. Both strategies retain their original separators and deterministic export keys. No additional dependency or request is introduced.

APA 7 and Vancouver remain pending authoritative structured author names and style-specific acceptance tests.

The DOI verification API now has a separate [Crossref author enrichment](crossref-author-enrichment.md) contract. It is not automatically merged with OpenAlex export records; style formatting and browser integration remain pending.
