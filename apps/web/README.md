# EvidenceOS Academic Research Web

A responsive Next.js / TypeScript / Tailwind CSS workspace backed by the existing FastAPI academic APIs.

## Features

- Live OpenAlex academic search (`query`, `limit`), author/year/DOI/source details.
- Crossref DOI metadata verification with optional expected title.
- Result-level **Verify DOI** shortcut that prefills the verification form.
- Browser-local RIS and BibTeX downloads of up to 25 current search results, with duplicate identifiers removed. Available journal, volume, issue and page details are included; partial records require manual metadata review; APA/Vancouver and reference-manager import acceptance remain pending. See [bibliography export](../../docs/bibliography-export.md).
- Explicit loading, empty, offline, provider failure, and validation states.
- No fake results, no credentials sent to the browser, and no scientific claim verification assertions.
- Browser calls use same-origin Next.js API route handlers that forward requests to the existing FastAPI service. `BACKEND_API_URL` is server-side only.
- Responsive and accessible labels, status updates, and keyboard navigation.

## Docker (recommended)

From repository root with `.env` in place:

```powershell
docker compose up --build -d
```

Web: http://localhost:3001  
FastAPI Swagger: http://localhost:8001/docs

Set `EVIDENCEOS_WEB_HOST_PORT` in root `.env` to override 3001 if it is occupied. `BACKEND_API_URL=http://api:8000` is set internally in `compose.yaml`.

## Local Node.js development

Requires Node.js >= 20.9.0, a running backend, and npm access:

```powershell
cd apps/web
npm ci
$env:BACKEND_API_URL="http://127.0.0.1:8001"
npm run dev
```

Then open http://localhost:3000. Run `npm run check` and `npm run build` for quality checks.

## Security and limitations

Local development only by default. Optional OIDC Authorization Code + PKCE, encrypted browser sessions with Redis revocation, project-scoped RBAC and authenticated Redis API rate limits are implemented. Local and service-token modes are single-operator modes, not production tenant isolation. See [production readiness](../../docs/production-readiness.md). Do **not** expose this app directly on the public internet. The Next.js proxy validates parameters, forwards only fixed route paths, and never receives OpenAlex credentials. The backend reads the OpenAlex API key from root `.env`; secrets should never be committed to GitHub. This app only checks bibliographic records, **not** whether an article's conclusions support a scientific claim.

The npm lockfile is committed; CI and Docker use `npm ci` for reproducible installs.

The session registry and refresh lock use node-redis 6, which speaks the RESP3
protocol by default and therefore needs **Redis 6 or newer**. Compose and CI
use Redis 7; a managed Redis chosen for a deployment must support RESP3.

## PDF evidence candidate retrieval

Enter a claim and select a searchable PDF in Import evidence passages from PDF.
Choose Find passages, review page-grounded candidate snippets and click
Use selected excerpts in assessment. Only clicking Assess claim sends chosen
text to Groq. Max 8 MiB / 30 pages, no OCR, no PDF storage.

## Scientific literature extraction

Use the Scientific Literature Intelligence card below the metadata matrix.
Upload a searchable PDF, consent to Groq processing of selected excerpts,
and analyze. Up to five PDF profiles can be compared and exported as CSV.
See [scientific literature intelligence](../../docs/scientific-literature-intelligence.md).

## Further documentation

[Research workspace](../../docs/research-workspace.md) · [Research library](../../docs/research-library-gap-analysis.md) · [OIDC browser login](../../docs/oidc-browser-pkce.md) · [Master roadmap](../../docs/roadmap.md).

The bibliography engine uses separate RIS and BibTeX strategies behind an internal typed registry. Existing export formats and download behavior remain unchanged. Author display names remain unsplit.

The additive DOI verification response can carry `crossref_authors`; the current UI does not merge these names into bibliography exports. APA/Vancouver formatting and preview remain pending.

### Journal citation drafts

Select Verify DOI on a search result, verify the prefilled DOI and title, then choose APA 7 or Vancouver in the journal citation draft panel. Select the read-only text to copy, or download the single-reference UTF-8 TXT draft with review notes. Review the displayed warnings; these are journal-only plain-text drafts, not complete style-conformant reference lists. See [bibliography export](../../docs/bibliography-export.md).

Add a usable journal draft to the reference collection after DOI verification. Add up to 25 unique DOIs across searches; remove or clear entries and download a reference-list TXT draft. APA uses approximate alphabetical order; Vancouver follows addition order, not manuscript citation order. The collection is in memory only and disappears on reload. Review all notes before citing.

Formatted HTML drafts can be downloaded for single references and collections. APA journal/volume italics and a half-inch hanging indent are generated from semantic text spans, not raw provider HTML. Open the HTML in a browser or compatible word processor and review formatting; native DOCX and Word acceptance are not yet verified.

The Persistent citation library panel saves verified bibliographic identities to a selected academic project. It is distinct from the temporary APA/Vancouver collection. The existing backend roles are authoritative; the browser gateway checks project/DOI response consistency. Browser acceptance and persistent styled export remain pending.

The persistent citation panel displays source-reported journal, publication type, volume, issue, page string and article number when available. Legacy/missing metadata remains absent; no guessed values or automatic refresh.

Persistent citation export: explicitly select up to 25 saved project records for APA 7/Vancouver TXT or HTML drafts, BibTeX or RIS. Existing formatter strategies and bounded downloads are reused. Incomplete records are rejected for styled export rather than silently omitted; generic machine exports remain available. Actual browser downloads and reference-manager import acceptance remain pending.

Native Word draft export: APA 7 and Vancouver `.docx` for the persistent selection and temporary reference collection. Reuses citation spans and ordering, adds real italic runs, 0.5-inch hanging indent, double line spacing and native Vancouver numbering. The dependency-free bounded STORE ZIP contains only five static OOXML parts, escaped text, no external relationships, macros or personal document properties. 1–25 references and 4 MiB package limit; incomplete metadata is rejected. Automated ZIP/OOXML structure tests do not replace real Word/browser acceptance or full citation-style conformance.

Run the isolated citation library browser scenario after `npm ci` and `npm run build` (`@playwright/test` is a locked devDependency): `npx playwright install chromium`, then `npx playwright test --config playwright.citation.config.mjs`. Requires Python 3 (`python3`, or set `PYTHON`) for independent DOCX archive/XML validation. Synthetic projects only; ports 13101/18101, no production database or provider credentials.

Persistent citation metadata revisions: select Manage metadata revisions, enter the exact publication title, and explicitly refresh through Crossref. Load revision history to compare archived display fields with the current version. Conflicts require a reload; no automatic retries. Backend authorization remains authoritative. Chromium synthetic acceptance covers the revision workflow and downloads.
