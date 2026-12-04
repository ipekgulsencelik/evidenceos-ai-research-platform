/** Static, escaped HTML references; no scripts, links, external assets or raw provider markup. */
import { assertDraftRenderBudget, assertSingleDraftRenderBudget } from "./export-budget";
import { boundedTextArtifact, type TextDownloadArtifact } from "./citation-download";
import { orderCitations, COLLECTION_LIMIT, type CitationEntry } from "./citation-collection";
import type { CitationSpan, JournalCitationPreview, JournalCitationStyle } from "./journal-citation";

function escapeHtml(text: string): string {
  return text.replace(/[&<>"']/g, char => {
    switch (char) {
      case "&": return "&amp;";
      case "<": return "&lt;";
      case ">": return "&gt;";
      case '"': return "&quot;";
      default: return "&#39;";
    }
  });
}
interface RichReference {
  spans: readonly CitationSpan[];
  warnings: readonly string[];
}
function documentFor(entries: readonly RichReference[], style: JournalCitationStyle, collection: boolean): string {
  if (style !== "apa7" && style !== "vancouver") throw new Error("Unsupported citation style.");
  const paragraphs = entries.map((entry, i) => {
    const body = entry.spans.map(span => span.italic === true && style === "apa7"
      ? "<em>" + escapeHtml(span.text) + "</em>" : escapeHtml(span.text)).join("");
    const number = style === "vancouver" && collection ? (i + 1) + ". " : "";
    return '<p style="margin-left:0.5in;text-indent:-0.5in;margin-top:0;margin-bottom:12pt;line-height:2;">' + number + body + "</p>";
  }).join("\n");
  const notes = entries.map((entry, i) => "<li>Reference " + (i + 1) + "<ul>" +
    entry.warnings.map(w => "<li>" + escapeHtml(w) + "</li>").join("") + "</ul></li>").join("");
  const orderNote = collection ? (style === "apa7" ? "Approximate alphabetical order; review author order and year suffixes."
    : "Numbered by addition order; reconcile with first appearance in your manuscript.") : "";
  return '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">' +
    '<meta http-equiv="Content-Security-Policy" content="default-src &apos;none&apos;; style-src &apos;unsafe-inline&apos;">' +
    '<title>EvidenceOS reference draft</title></head><body style="font-family:serif;font-size:12pt;">' +
    '<h1>Reference draft — manual review required</h1><p>' + orderNote + '</p>' +
    paragraphs + '<h2>Review notes</h2><ol>' + notes + '</ol></body></html>\n';
}
export function richJournalArtifact(preview: JournalCitationPreview, style: JournalCitationStyle): TextDownloadArtifact {
  if (!preview.ok) throw new Error("A usable citation draft is required.");
  assertSingleDraftRenderBudget(preview.spans, preview.warnings, preview.text);
  return boundedTextArtifact("evidenceos-" + style + "-citation-draft.html",
    documentFor([preview], style, false), "text/html;charset=utf-8");
}
export function richCollectionArtifact(entries: readonly CitationEntry[], style: JournalCitationStyle): TextDownloadArtifact {
  if (!entries.length || entries.length > COLLECTION_LIMIT || new Set(entries.map(e => e.doi)).size !== entries.length) {
    throw new Error("A collection of 1–25 unique references is required.");
  }
  assertDraftRenderBudget(entries, style);
  const ordered = orderCitations(entries, style);
  return boundedTextArtifact("evidenceos-" + style + "-reference-list-draft.html",
    documentFor(ordered.map(entry => ({ spans: entry.spans[style], warnings: entry.warnings[style] })), style, true),
    "text/html;charset=utf-8");
}
