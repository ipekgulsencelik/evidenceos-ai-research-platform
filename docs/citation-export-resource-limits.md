# Citation export resource limits

The final artifact remains limited to 4 MiB (UTF-8 text or complete ZIP package).
A separate conservative **256 Ki UTF-16 code unit** work budget rejects oversized
saved citation selections before preparing both citation styles or machine-format
exports. It counts stored textual metadata and all structured author fields without
creating an encoded copy. Formatted TXT, HTML and DOCX collection rendering also
checks the combined selected-style text, author ordering keys, titles, DOI, spans
and review warnings before sorting or escaping. A reference may contain at most
64 spans and 64 warnings; single-draft TXT/HTML checks use the same work budget.
The counts intentionally include repeated representations and are not file sizes.

The maximum 25 references, per-record validation, project scope checks and final
4 MiB artifact checks remain unchanged. Over-budget exports fail visibly and never
silently truncate the bibliography. Select fewer references to retry. An individual
unusually large byline may itself exceed the budget; the saved record is not deleted
or modified. DOCX XML escaping now uses a Unicode-aware regex instead of allocating
per-character arrays; supplementary Unicode survives and invalid XML characters
are replaced.

These are deterministic input-work bounds, not measured browser heap or latency
guarantees. They apply to saved export orchestration and formatted-draft artifact
rendering, not global API responses, search-result ingestion, or direct generic
search bibliography formatting. The regression suite covers excessive valid
author fields, text amplification, empty-fragment amplification, exact budget
boundary and XML Unicode preservation. Real Chromium smoke tests continue to cover
normal eight-format exports.
