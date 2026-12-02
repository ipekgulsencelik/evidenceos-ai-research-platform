/** Deterministic, local-only export of available academic search metadata.
 * No inference of publication type, author surname, journal or verification status.
 */
import type { AcademicWork, CitationAuthor } from "./academic";
import type { SavedCitation } from "./saved-citations";

export type BibliographyFormat = "bibtex" | "ris";

function clean(value: string): string {
  return value.replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g, " ").replace(/\s+/g, " ").trim();
}

function latex(value: string): string {
  const replacements: Record<string, string> = {
    "\\": "\\textbackslash{}", "{": "\\{", "}": "\\}", "%": "\\%",
    "&": "\\&", "#": "\\#", "$": "\\$", "_": "\\_",
    "~": "\\textasciitilde{}", "^": "\\textasciicircum{}",
  };
  return clean(value).replace(/[\\{}%&#$_~^]/g, char => replacements[char]);
}

function safeDoi(value: string | null): string | null {
  if (!value) return null;
  const doi = value.trim().replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "");
  return doi.length <= 255 && /^10\.\d{4,9}\/[!-~]+$/.test(doi) ? doi.toLowerCase() : null;
}

function safeUrl(value: string): string | null {
  try {
    const url = new URL(value);
    return (url.protocol === "https:" || url.protocol === "http:") && !url.username && !url.password
      ? url.href : null;
  } catch { return null; }
}

function yearOf(work: AcademicWork): number | null {
  const year = work.publication_year;
  return typeof year === "number" && Number.isInteger(year) && year >= 1 && year <= 9999 ? year : null;
}

interface NormalizedRecord {
  title: string;
  authors: string[];
  year: number | null;
  doi: string | null;
  url: string | null;
  journal: string;
  volume: string;
  issue: string;
  first: string;
  last: string;
  article: boolean;
  structuredAuthors?: readonly CitationAuthor[];
  rawPages?: string;
  articleNumber?: string;
}

interface CitationFormatter {
  format(record: NormalizedRecord, index: number): string;
  separator: string;
  terminator: string;
}

function formatRis({ title, authors, year, doi, url, journal, volume, issue, first, last, article, rawPages, articleNumber }: NormalizedRecord): string {
  const lines = ["TY  - " + (article ? "JOUR" : "GEN"), "TI  - " + title];
  for (const author of authors) lines.push("AU  - " + author);
  if (year !== null) lines.push("PY  - " + year);
  if (journal) lines.push("JO  - " + journal);
  if (volume) lines.push("VL  - " + volume);
  if (issue) lines.push("IS  - " + issue);
  if (rawPages) lines.push("SP  - " + rawPages);
  else {
    if (first) lines.push("SP  - " + first);
    if (last) lines.push("EP  - " + last);
  }
  if (articleNumber) lines.push("N1  - Article number: " + articleNumber);
  if (doi) lines.push("DO  - " + doi);
  if (url) lines.push("UR  - " + url);
  lines.push("ER  - ");
  return lines.join("\r\n");
}

function formatBibtex({ title, authors, year, doi, url, journal, volume, issue, first, last, article, structuredAuthors, rawPages, articleNumber }: NormalizedRecord, index: number): string {
  const fields = ["  title = {" + latex(title) + "}"];
  // Preserve display names as literals rather than guessing surname boundaries.
  if (structuredAuthors?.length) fields.push("  author = {" + structuredAuthors.map(a =>
    a.literal_name ? "{" + latex(a.literal_name) + "}" : "{" + latex(a.family_name ?? "") + "}" + (a.given_name ? ", " + latex(a.given_name) : ""),
  ).join(" and ") + "}");
  else if (authors.length) fields.push("  author = {" + authors.map(a => "{" + latex(a) + "}").join(" and ") + "}");
  if (year !== null) fields.push("  year = {" + year + "}");
  if (journal) fields.push("  journal = {" + latex(journal) + "}");
  if (volume) fields.push("  volume = {" + latex(volume) + "}");
  if (issue) fields.push("  number = {" + latex(issue) + "}");
  if (rawPages) fields.push("  pages = {" + latex(rawPages) + "}");
  else if (first || last) fields.push("  pages = {" + latex(first && last && first !== last ? first + "--" + last : first || last) + "}");
  if (articleNumber) fields.push("  note = {" + latex("Article number: " + articleNumber) + "}");
  if (doi) fields.push("  doi = {" + latex(doi) + "}");
  if (url) fields.push("  url = {" + latex(url) + "}");
  return (article ? "@article" : "@misc") + "{evidenceos" + index + ",\n" + fields.join(",\n") + "\n}";
}

const formatters: Readonly<Record<BibliographyFormat, CitationFormatter>> = {
  ris: { format: formatRis, separator: "\r\n\r\n", terminator: "\r\n" },
  bibtex: { format: formatBibtex, separator: "\n\n", terminator: "\n" },
};

export function exportBibliography(works: readonly AcademicWork[], format: BibliographyFormat): string {
  if (!Object.prototype.hasOwnProperty.call(formatters, format)) throw new Error("Unsupported bibliography format");
  const formatter = formatters[format];
  if (works.length > 25) throw new Error("Export at most 25 search records");
  const seenDois = new Set<string>();
  const seenIds = new Set<string>();
  const entries: string[] = [];
  for (const work of works) {
    const title = clean(work.title);
    if (!title) continue;
    const doi = safeDoi(work.doi);
    const id = clean(work.source_id);
    if ((doi && seenDois.has(doi)) || (id && seenIds.has(id))) continue;
    if (doi) seenDois.add(doi);
    if (id) seenIds.add(id);
    const authors = work.authors.map(clean).filter(Boolean);
    const year = yearOf(work);
    const url = safeUrl(work.source_url);
    const journal = clean(work.journal ?? "");
    const volume = clean(work.volume ?? "");
    const issue = clean(work.issue ?? "");
    const first = clean(work.first_page ?? "");
    const last = clean(work.last_page ?? "");
    const article = work.publication_type === "article" && Boolean(journal);
    entries.push(formatter.format({ title, authors, year, doi, url, journal, volume, issue, first, last, article }, entries.length + 1));
  }
  return entries.length ? entries.join(formatter.separator) + formatter.terminator : "";
}


/** Export stored Crossref identities. Raw page strings are not split heuristically. */
export function exportSavedBibliography(entries: readonly SavedCitation[], format: BibliographyFormat): string {
  if (!Object.prototype.hasOwnProperty.call(formatters, format)) throw new Error("Unsupported bibliography format");
  if (!entries.length || entries.length > 25) throw new Error("Select 1–25 saved references.");
  const formatter = formatters[format];
  const records = entries.map((entry, index) => {
    const doi = safeDoi(entry.doi);
    const title = clean(entry.title);
    if (!doi || !title || !entry.authors.length) throw new Error("Invalid saved reference.");
    const journal = entry.publication_type === "journal-article" ? clean(entry.journal ?? "") : "";
    const authors = entry.authors.map(a => clean(a.literal_name || [a.family_name, a.given_name].filter(Boolean).join(", "))).filter(Boolean);
    return formatter.format({
      title, authors, structuredAuthors: entry.authors, doi, url: null,
      year: entry.publication_year, journal, volume: clean(entry.volume ?? ""),
      issue: clean(entry.issue ?? ""), first: "", last: "",
      rawPages: clean(entry.pages ?? ""), articleNumber: clean(entry.article_number ?? ""),
      article: Boolean(journal),
    }, index + 1);
  });
  return records.join(formatter.separator) + formatter.terminator;
}
