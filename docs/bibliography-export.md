# Bibliography export

Academic search results can be exported locally in the browser as RIS or BibTeX. Up to 25 current search records are supported. Duplicate normalized DOI or source IDs are removed. Missing fields are omitted; author display names are preserved, not split into assumed surnames. Generic RIS GEN and BibTeX misc records avoid inferring publication types. No AI, new API calls or server persistence is involved.

The export is partial metadata, not a verified citation or scientific evidence. Journal, volume, issue, pages and structured author names are not available in the current API contract. APA 7 and Vancouver formatting and actual reference-manager import acceptance tests remain future work. Review imported records before use. Unit tests cover formatting, escaping, duplicates, missing metadata and record limits.

## Usage

1. Search for papers on the Academic Research page.
2. Choose BibTeX or RIS in Export bibliography.
3. Select Download current results and review the file before importing it into a reference manager.

## Implementation and testing

- `apps/web/src/lib/bibliography.ts`: pure formatting, normalization, escaping and deduplication.
- `apps/web/src/components/bibliography-export.tsx`: browser download and accessible error state.
- `apps/web/src/lib/bibliography.test.ts`: five regression tests, included by `npm run check`.

The feature is proposed in PR #58; check its CI and merge state before assuming it is available on main. No live reference-manager acceptance test has been recorded.
