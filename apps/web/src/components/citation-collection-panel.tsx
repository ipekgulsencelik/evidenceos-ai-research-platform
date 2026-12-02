"use client";

import { useState } from "react";
import { orderCitations, COLLECTION_LIMIT, type CitationEntry } from "@/lib/citation-collection";
import type { JournalCitationStyle } from "@/lib/journal-citation";
import { collectionArtifact } from "@/lib/citation-download";
import { downloadTextArtifact, downloadDocxArtifact } from "@/lib/browser-download";
import { docxCollectionArtifact } from "@/lib/docx-citation";
import { richCollectionArtifact } from "@/lib/rich-citation";

export function CitationCollectionPanel({ entries, onRemove, onClear }: {
  entries: readonly CitationEntry[];
  onRemove: (doi: string) => void;
  onClear: () => void;
}) {
  const [style, setStyle] = useState<JournalCitationStyle>("apa7");
  const [error, setError] = useState<string | null>(null);
  const ordered = orderCitations(entries, style);
  function download(html: boolean) {
    setError(null);
    try { downloadTextArtifact(html ? richCollectionArtifact(entries, style) : collectionArtifact(entries, style)); }
    catch { setError("Reference list download could not be completed."); }
  }
  function downloadWord() {
    setError(null);
    try { downloadDocxArtifact(docxCollectionArtifact(entries, style)); }
    catch { setError("Word reference draft download could not be completed."); }
  }
  return (
    <section className="card panel-pad" aria-label="Reference draft collection" style={{ marginTop: 12, marginBottom: 12 }}>
      <h3 className="small-title">Reference draft collection ({entries.length}/{COLLECTION_LIMIT})</h3>
      <p className="small-sub">Session only. Verify each journal article and add its draft. Reloading clears this list.</p>
      <label>
        Collection style
        <select className="field" value={style} onChange={e => { setError(null); setStyle(e.target.value === "vancouver" ? "vancouver" : "apa7"); }}>
          <option value="apa7">APA 7 (draft)</option>
          <option value="vancouver">Vancouver (draft)</option>
        </select>
      </label>
      <p className="small-sub">{style === "apa7" ? "Approximate alphabetical order. Review same-author/year suffixes and author ordering." : "Numbered by addition order. Check the order of first citation in your manuscript."}</p>
      {!entries.length ? <p>No references added.</p> : (
        <>
          <ol style={{ paddingLeft: 20, listStyleType: style === "apa7" ? "none" : "decimal" }}>
            {ordered.map(entry => <li key={entry.doi} style={{ marginBottom: 12 }}>
              <p style={{ marginLeft: "0.5in", textIndent: "-0.5in", lineHeight: 2 }}>{entry.spans[style].map((span, index) => span.italic ? <em key={index}>{span.text}</em> : <span key={index}>{span.text}</span>)}</p>
              <button type="button" className="link-btn" aria-label={"Remove " + entry.title} onClick={() => { setError(null); onRemove(entry.doi); }}>Remove</button>
            </li>)}
          </ol>
          <button type="button" className="primary-btn" onClick={() => download(false)}>Download reference list draft (.txt)</button>
          <button type="button" className="link-btn" onClick={() => download(true)}>Download formatted list (.html)</button>
          <button type="button" className="link-btn" onClick={downloadWord}>Download Word draft (.docx)</button>
          <button type="button" className="link-btn" onClick={() => { setError(null); onClear(); }}>Clear collection</button>
        </>
      )}
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
