# Bibliography export

Academic search results can be exported locally in the browser as RIS or BibTeX. Up to 25 current search records are supported. Duplicate normalized DOI or source IDs are removed. Missing fields are omitted; author display names are preserved, not split into assumed surnames. RIS JOUR and BibTeX article are used only when OpenAlex reports article type and a journal source. Otherwise generic records are used. No AI, new API calls or server persistence is involved.

The export is partial metadata, not a verified citation or scientific evidence. Journal, volume, issue and pages are included when available from OpenAlex; missing fields are omitted. Ordered author_details preserve provider-reported display names, author IDs and ORCID values. RIS/BibTeX exports continue to use display names; Crossref structured authors are used separately for journal citation drafts. Full APA 7/Vancouver conformance and actual reference-manager import acceptance remain future work. Review imported records before use. Unit tests cover formatting, escaping, duplicates, missing metadata and record limits.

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

APA 7 and Vancouver journal-only plain-text drafts use a separate typed strategy registry; RIS/BibTeX behavior is unchanged.

The DOI verification API now has a separate [Crossref author enrichment](crossref-author-enrichment.md) contract. It is not automatically merged with OpenAlex export records; journal draft preview consumes the enriched result explicitly.

## Journal citation draft preview

Select Verify DOI on a journal article and verify the prefilled DOI/title. Choose APA 7 or Vancouver and select the read-only text to copy, or use Download citation draft (.txt). A matching verified DOI, strictly consistent title, nonempty structured Crossref byline, OpenAlex article/journal metadata and a usable consistent year are required. A mismatched or missing record is rejected. No new provider requests. Missing optional volume/issue/pages are flagged; names and journal abbreviations are not guessed. APA uses first 19 plus last author for 21 or more names; the Vancouver draft retains all names and full journal title. Plain-text output lacks APA italics, hanging indent, list ordering and full capitalization handling; Vancouver needs manual journal abbreviation, page and institution-specific review. Original publication and Crossref deposit still require human review. A separate session-only batch draft export is available; formatted HTML drafts are available; full conformance certification remains pending.

References: https://apastyle.apa.org/style-grammar-guidelines/references/examples/journal-article-references and https://www.ncbi.nlm.nih.gov/books/NBK7282/.

## Download boundary

`citation-download.ts` prepares deterministic UTF-8 text artifacts and fixed filenames; `browser-download.ts` owns the DOM and object URL lifecycle. Both RIS/BibTeX and journal draft downloads share the adapter. Artifacts are capped at 4 MiB of UTF-8 bytes. Single draft TXT files retain manual-review warnings; invalid previews cannot be downloaded. Existing RIS/BibTeX payloads and filenames are unchanged within the size limit. Tests cover artifact types, names, byte limits, and draft warnings. Manual browser download and reference-manager acceptance are still required.

## Reference draft collection

After verifying a selected journal article, click Add to reference collection. The immutable in-memory collection accepts at most 25 unique normalized DOIs, with both preview strategies required to pass. It retains explicit draft text and review warnings, not authentication tokens or PDFs. Search changes do not clear it; page reload does. Entries can be removed or cleared. APA ordering is approximate English alphabetical by structured author sequence, then year and title; same-author/year suffixes and full APA ordering rules require manual review. Vancouver numbering follows addition order, not manuscript first appearance. TXT download includes per-entry review notes and the existing 4 MiB UTF-8 boundary. No new API calls, persistence or dependency. Actual browser acceptance and reference-manager imports remain pending.

## Formatted HTML drafts

Both single and collection exports offer static UTF-8 HTML alongside existing TXT. APA journal and volume use italic semantic spans; issue and pages remain upright. The preview and HTML use a half-inch hanging indent and double line spacing. All source strings and review notes are HTML-escaped, with no executable script, hyperlinks, external resources or provider markup interpreted as HTML. A restrictive document CSP is included; the 4 MiB output limit remains. HTML can be opened or copied into compatible word processors, but Word import fidelity, native DOCX and full style conformance are not validated. Review notes are retained. Existing TXT, RIS and BibTeX remain available.
