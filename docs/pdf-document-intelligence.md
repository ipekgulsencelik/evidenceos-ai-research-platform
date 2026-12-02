# PDF Document Intelligence — Phase 2.1

This increment adds local extraction of selectable PDF text and deterministic
retrieval of page-grounded candidate passages to populate the existing EvidenceOS
AI Evidence Review form. It is a human-in-the-loop tool, not a full research-paper
understanding system.

## Workflow

1. In Evidence Review, write a claim (10–500 characters).
2. Select a PDF you are authorized to process (max 8 MiB, 30 pages).
3. Click Find passages. The browser sends the PDF to the local Next.js server,
   which forwards it to the local FastAPI backend.
4. The backend parses the PDF with pypdf, extracting selectable text with page
   numbers. Uploaded PDFs and extracted passages are not persisted by EvidenceOS.
5. A deterministic lexical ranking algorithm compares claim terms with exact
   overlapping text windows. Up to three unchanged candidates are returned,
   each identified by an original page number.
6. Review candidate excerpts against the original document and choose
   Use selected excerpts in assessment.
7. Only Assess claim sends the claim and selected excerpts to Groq. This gives
   preliminary LLM judgments, which always require human review.

An empty result means keyword overlap did not find a match; it does not prove
the document lacks evidence. The lexical score is not AI confidence or claim support.

## Limitations

- Scanned/image-only PDFs are unsupported (no OCR in this increment).
- Password-protected, damaged, oversized and textless PDFs return clear errors.
- PDF extraction may lose formatting, ligatures and column order. Page locators
  refer to 1-indexed PDF pages, not printed journal page labels.
- Filename and page numbers are not DOI or bibliographic verification.
- No file is transmitted to Groq on upload, but selected excerpts are sent
  externally if the user chooses Assess claim.
- This local-only development version has no authentication, rate limiting,
  malware scanning, parser sandbox, multi-user isolation or production-ready
  retention and privacy controls. Never expose its upload endpoint publicly.
- Do not upload patient records, confidential legal documents, sensitive
  identifiable material or text for which you lack processing rights.

## Local run

In the project root PowerShell:

    git switch main
    git pull origin main
    docker compose up --build -d
    docker compose ps

Open http://localhost:3001 and use PDF import in AI-assisted claim assessment.

## API

    POST /api/v1/documents/retrieve-passages
    multipart/form-data: file (PDF), claim (text 10-500 chars)

    200: title, sha256, page_count, text_page_count,
         passages [{source_id, title, locator, passage, matched_terms, lexical_score}], caveat
    413: size/complexity limits exceeded (including pypdf's internal limits)
    422: invalid, encrypted, scanned/textless PDF, invalid claim, or the PDF
         could not be parsed within the time or memory budget
    503: all parser slots busy (Retry-After: 5)

No original document text or uploaded binary is stored as part of retrieval.

## Architecture

- domain/entities/document.py: immutable typed document and result objects
- domain/ports/document.py: extraction protocol
- infrastructure/providers/pypdf_document.py: local bounded PDF adapter
- infrastructure/providers/isolated_pdf.py: runs that adapter in a killable,
  memory-capped child process (see "Parser isolation")
- application/use_cases/document.py: deterministic retrieval engine
- presentation/api/routes/document.py: HTTP upload, async offload
- Next.js same-origin route: bounded upload forwarding
- Next.js component: human review and explicit selection

## Parser isolation

pypdf is pure Python and hostile PDFs can make it spend unbounded CPU or
memory. A thread cannot be stopped from outside, so every parse used by the
API (passage retrieval and literature analysis) runs in a separate process:

| Setting | Default | Range | Effect |
| --- | --- | --- | --- |
| `EVIDENCEOS_PDF_PARSE_TIMEOUT_SECONDS` | 20 | 1–120 | Child is killed; HTTP 422 |
| `EVIDENCEOS_PDF_PARSE_MEMORY_MB` | 1024 | 256–8192 | `RLIMIT_AS` in the child (Linux); HTTP 422 |
| `EVIDENCEOS_PDF_PARSE_MAX_CONCURRENCY` | 2 | 1–16 | Parses per API process; a request that waits longer than the timeout for a slot gets HTTP 503 |

- Children are forked from a single-threaded `forkserver` that preloads
  pypdf, never from the multi-threaded API process.
- Oversized uploads are rejected before any child is started.
- A crashed or OOM-killed child is reported as a client error, not a 500;
  parser internals are never returned to clients.
- Every `pypdf` error (not only `PdfReadError`) now maps to 413/422. Before,
  for example `LimitReachedError` on a 160 KB crafted PDF escaped as HTTP 500
  after about 5 s of CPU.

Limits are per API process (the Dockerfile runs one uvicorn worker). This is
defence in depth, not a sandbox: the child still runs as the API user with
network access. Before a production release, also add malware scanning, identity/RBAC, rate limits, privacy controls, retention,
audit trails and robust evaluation across realistic PDF layouts.
