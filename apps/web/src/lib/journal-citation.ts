/** Journal-only reference drafts; not a full APA/NLM conformance engine. */
import type { AcademicWork, CitationAuthor, CitationCheck } from "./academic";
import type { SavedCitation } from "./saved-citations";

export type JournalCitationStyle = "apa7" | "vancouver";
export interface CitationSpan {
  readonly text: string;
  readonly italic?: boolean;
}
export type JournalCitationPreview =
  | { ok: true; text: string; warnings: readonly string[]; spans: readonly CitationSpan[] }
  | { ok: false; reason: string };

const clean = (s: string | null | undefined): string =>
  (s ?? "").replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/g, " ").replace(/\s+/g, " ").trim();
// Inline markup that providers embed in titles (HTML, JATS, MathML). Only these
// known tags are removed, so a literal "<" in a title such as "x < 5" survives.
const INLINE_MARKUP =
  /<\/?(?:(?:mml|jats):[a-z][a-z0-9-]*|i|b|em|strong|sup|sub|scp|sc|u|span|italic|bold|small|math)(?:\s[^<>]*)?\/?>/gi;
const NAMED_ENTITIES: Readonly<Record<string, string>> = {
  amp: "&", lt: "<", gt: ">", quot: "\"", apos: "'", nbsp: " ",
};
function decodeEntities(s: string): string {
  return s.replace(/&(?:#(\d{1,7})|#x([0-9a-f]{1,6})|([a-z]+));/gi, (match, dec, hex, named) => {
    if (named) {
      const key = String(named).toLowerCase();
      return Object.prototype.hasOwnProperty.call(NAMED_ENTITIES, key) ? NAMED_ENTITIES[key] : match;
    }
    const code = dec ? Number(dec) : parseInt(hex, 16);
    return code > 0 && code <= 0x10ffff && (code < 0xd800 || code > 0xdfff) ? String.fromCodePoint(code) : match;
  });
}
/** Provider title or journal as plain text: markup removed, entities decoded. */
const plainText = (s: string | null | undefined): string =>
  clean(decodeEntities(clean(s).replace(INLINE_MARKUP, "")));
const normalizedTitle = (s: string): string => plainText(s).toLowerCase();
/** DOI without resolver prefix, in its original case; null if not a DOI. */
function bareDoi(s: string | null): string | null {
  const doi = clean(s).replace(/^https?:\/\/(?:dx\.)?doi\.org\//i, "").replace(/^doi:\s*/i, "");
  return /^10\.\d{4,9}\/[!-~]+$/.test(doi) && doi.length <= 255 ? doi : null;
}
/** DOIs are case-insensitive: compare in lower case, display as registered. */
function doiOf(s: string | null): string | null {
  return bareDoi(s)?.toLowerCase() ?? null;
}
/** Percent-encode characters that are unsafe in a doi.org URL path. */
function doiUrl(doi: string): string {
  return "https://doi.org/" + doi.replace(/[%"#?<>\\^`{|}[\]]/g,
    c => "%" + c.charCodeAt(0).toString(16).toUpperCase().padStart(2, "0"));
}
function period(s: string): string {
  return /[.!?]$/.test(s) ? s : s + ".";
}
function initials(given: string, dotted: boolean): string {
  // Preserve hyphenated given names. Do not infer names from display strings.
  // Joined initials ("J.A.") are split on dots, so each letter is kept.
  const initial = (segment: string): string => {
    const letter = Array.from(segment).find(c => /\p{L}/u.test(c));
    if (!letter) return "";
    // Some letters expand when uppercased ("ß" -> "SS"); keep those as written.
    const upper = letter.toUpperCase();
    return (Array.from(upper).length === 1 ? upper : letter) + (dotted ? "." : "");
  };
  return given.split(/\s+/).filter(Boolean).map(word => word.split("-").map(part =>
    part.split(".").map(initial).filter(Boolean).join(dotted ? " " : ""),
  ).filter(Boolean).join(dotted ? "-" : "")).filter(Boolean).join(dotted ? " " : "");
}
interface JournalRecord {
  authors: readonly CitationAuthor[];
  title: string;
  journal: string;
  year: number;
  volume: string;
  issue: string;
  pages: string;
  doi: string;
}
function name(author: CitationAuthor, apa: boolean): string {
  const literal = clean(author.literal_name);
  if (literal) return literal;
  const family = clean(author.family_name);
  const short = initials(clean(author.given_name), apa);
  return short ? family + (apa ? ", " : " ") + (apa ? short : Array.from(short).slice(0, 2).join("")) : family;
}
function apa7(r: JournalRecord): readonly CitationSpan[] {
  const authors = r.authors.map(a => name(a, true));
  const byline = authors.length > 20
    ? authors.slice(0, 19).join(", ") + ", . . . " + authors[authors.length - 1]
    : authors.length === 1 ? authors[0] : authors.slice(0, -1).join(", ") + ", & " + authors[authors.length - 1];
  const italic = r.journal + (r.volume ? ", " + r.volume : "");
  // Issue is not italic; without a volume it follows the journal after a comma.
  const issue = r.issue ? (r.volume ? "(" + r.issue + ")" : ", (" + r.issue + ")") : "";
  const tail = issue + (r.pages ? ", " + r.pages : "");
  const suffix = /[.!?]$/.test(italic + tail) ? "" : ".";
  return [
    { text: period(byline) + " (" + r.year + "). " + period(r.title) + " " },
    { text: italic, italic: true },
    { text: tail + suffix + " " + doiUrl(r.doi) },
  ];
}
function vancouver(r: JournalRecord): readonly CitationSpan[] {
  const byline = r.authors.map(a => name(a, false)).join(", ");
  const issue = r.issue ? "(" + r.issue + ")" : "";
  return [{ text: period(byline) + " " + period(r.title) + " " + period(r.journal) + " " +
    period(String(r.year) + (r.volume || issue ? ";" + r.volume + issue : "") + (r.pages ? ":" + r.pages : "")) +
    " doi: " + r.doi + "." }];
}
const strategies: Readonly<Record<JournalCitationStyle, (r: JournalRecord) => readonly CitationSpan[]>> = { apa7, vancouver };

export function previewJournalCitation(work: AcademicWork, check: CitationCheck, style: JournalCitationStyle): JournalCitationPreview {
  if (!Object.prototype.hasOwnProperty.call(strategies, style)) return { ok: false, reason: "Unsupported citation style." };
  const doi = doiOf(work.doi);
  const metadata = check.metadata;
  if (!doi || check.status !== "verified" || !metadata || doiOf(check.doi) !== doi ||
      doiOf(metadata.doi) !== doi) {
    return { ok: false, reason: "Select the search result and verify its matching DOI and title." };
  }
  // DOI verification accepts similar titles; a draft needs the same title from both sources.
  if (!normalizedTitle(work.title) || normalizedTitle(work.title) !== normalizedTitle(metadata.title)) {
    return {
      ok: false,
      reason: "The DOI is verified, but the search result and Crossref titles differ (for example in punctuation or wording). " +
        "A draft needs the same title from both; check the original publication.",
    };
  }
  // Crossref's DOI is shown in its registered case (it matched case-insensitively above).
  const displayDoi = bareDoi(metadata.doi) ?? doi;
  const authors = check.crossref_authors;
  if (!authors?.length || authors.length > 1000 || authors.some(a =>
    clean(a.literal_name) ? Boolean(clean(a.given_name) || clean(a.family_name)) : !clean(a.family_name))) {
    return { ok: false, reason: "Structured Crossref authors are unavailable. Do not guess surnames." };
  }
  const journal = plainText(work.journal);
  if (work.publication_type !== "article" || !journal) return { ok: false, reason: "Only source-reported journal articles are supported." };
  const year = work.publication_year;
  if (year === null || !Number.isInteger(year) || year < 1 || year > 9999 ||
      (metadata.publication_year !== null && year !== metadata.publication_year)) {
    return { ok: false, reason: "Publication year is missing or inconsistent between providers." };
  }
  const volume = clean(work.volume), issue = clean(work.issue);
  const first = clean(work.first_page), last = clean(work.last_page);
  // A last page alone is not the article's page; omit it and warn below.
  const pages = !first ? "" : last && last !== first ? first + (style === "apa7" ? "–" : "-") + last : first;
  const warnings = [
    "Draft only: check the original publication, author spelling, title capitalization, and required style.",
    style === "apa7" ? "Plain text: apply italics to journal and volume and a hanging indent. HTML drafts include these styles."
      : "Full journal title and unshortened pages are retained; check required NLM abbreviation and journal-specific rules.",
  ];
  if (!volume || !issue || !pages) warnings.push("Some volume, issue, or page fields are unavailable; check whether they apply.");
  if (metadata.publication_year === null) warnings.push("Crossref did not supply a publication year.");
  if (authors.some(a => !clean(a.literal_name) && !clean(a.given_name))) warnings.push("At least one author has a family name only.");
  const spans = strategies[style]({
    authors, title: plainText(work.title), journal, year, volume, issue, pages, doi: displayDoi,
  });
  return { ok: true, text: spans.map(span => span.text).join(""), spans, warnings };
}


/** Format a stored Crossref snapshot directly, without inventing a search result or verification response. */
/** A single stored page range ("10-15", "e10–e15") with the style's dash:
 * en dash for APA, hyphen for Vancouver/NLM. Lists or unusual values such as
 * "10-15, 20-25" are left exactly as the source reported them. */
function styledPageRange(pages: string, style: JournalCitationStyle): string {
  const range = /^([A-Za-z]?\d+[A-Za-z]?)\s*[-\u2010-\u2015\u2212]\s*([A-Za-z]?\d+[A-Za-z]?)$/.exec(pages);
  return range ? range[1] + (style === "apa7" ? "–" : "-") + range[2] : pages;
}
export function previewSavedJournalCitation(saved: SavedCitation, style: JournalCitationStyle): JournalCitationPreview {
  if (!Object.prototype.hasOwnProperty.call(strategies, style)) return { ok: false, reason: "Unsupported citation style." };
  const doi = bareDoi(saved.doi), journal = plainText(saved.journal), title = plainText(saved.title);
  if (saved.publication_type !== "journal-article" || !journal || !title || !doi) {
    return { ok: false, reason: "Stored journal article metadata is incomplete." };
  }
  const year = saved.publication_year;
  if (year === null || !Number.isInteger(year) || year < 1 || year > 9999) return { ok: false, reason: "Publication year is unavailable." };
  const authors = saved.authors;
  if (!authors.length || authors.length > 1000 || authors.some(a =>
    clean(a.literal_name) ? Boolean(clean(a.given_name) || clean(a.family_name)) : !clean(a.family_name))) {
    return { ok: false, reason: "Structured authors are unavailable." };
  }
  const volume = clean(saved.volume), issue = clean(saved.issue);
  const sourcePages = clean(saved.pages), article = clean(saved.article_number);
  const pages = (sourcePages && styledPageRange(sourcePages, style)) || (article ? (style === "apa7" ? "Article " : "") + article : "");
  const warnings = [
    "Draft from stored Crossref metadata; review the original publication and current citation rules.",
    style === "apa7" ? "Plain text: italicize the journal and volume; HTML includes these styles."
      : "Full journal title and source-reported locator retained; check journal abbreviation and NLM rules.",
  ];
  if (!volume || !issue || !pages) warnings.push("Some volume, issue or locator fields are unavailable.");
  if (sourcePages && article) warnings.push("Both pages and article number were reported; pages are used in this draft. Review the locator.");
  if (authors.some(a => !clean(a.literal_name) && !clean(a.given_name))) warnings.push("At least one author has a family name only.");
  const spans = strategies[style]({ authors, title, journal, year, volume, issue, pages, doi });
  return { ok: true, text: spans.map(span => span.text).join(""), spans, warnings };
}
