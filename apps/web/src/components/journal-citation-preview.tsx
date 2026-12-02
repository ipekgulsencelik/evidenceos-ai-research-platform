"use client";

import { useState } from "react";
import type { AcademicWork, CitationCheck } from "@/lib/academic";
import { previewJournalCitation, type JournalCitationStyle } from "@/lib/journal-citation";
import { journalDraftArtifact } from "@/lib/citation-download";
import { downloadTextArtifact } from "@/lib/browser-download";
import { richJournalArtifact } from "@/lib/rich-citation";

export function JournalCitationPreviewPanel({ work, check, onAdd }: { work: AcademicWork; check: CitationCheck; onAdd: () => void }) {
  const [style, setStyle] = useState<JournalCitationStyle>("apa7");
  const preview = previewJournalCitation(work, check, style);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  function download(html: boolean) {
    setDownloadError(null);
    try {
      downloadTextArtifact(html ? richJournalArtifact(preview, style) : journalDraftArtifact(preview, style));
    } catch {
      setDownloadError("Citation draft download could not be completed.");
    }
  }
  return (
    <section aria-label="Journal citation draft" style={{ marginTop: 16 }}>
      <h3 className="small-title">Journal citation draft</h3>
      <label>
        Reference style
        <select value={style} onChange={event => { setDownloadError(null); setStyle(event.target.value === "vancouver" ? "vancouver" : "apa7"); }}>
          <option value="apa7">APA 7 (plain-text draft)</option>
          <option value="vancouver">Vancouver (plain-text draft)</option>
        </select>
      </label>
      <p className="hint-line">Based on the selected search result and the last DOI verification, not the current form fields.</p>
      {preview.ok ? (
        <>
          <label>
            Citation text (select to copy)
            <textarea readOnly value={preview.text} rows={5} style={{ width: "100%" }} />
          </label>
          <button type="button" className="primary-btn" onClick={() => download(false)}>Download citation draft (.txt)</button>
          <button type="button" className="link-btn" onClick={() => download(true)}>Download formatted draft (.html)</button>
          <p style={{ marginLeft: "0.5in", textIndent: "-0.5in", lineHeight: 2 }}>{preview.spans.map((span, index) => span.italic ? <em key={index}>{span.text}</em> : <span key={index}>{span.text}</span>)}</p>
          <button type="button" className="link-btn" onClick={onAdd}>Add to reference collection</button>
          {downloadError && <p role="alert">{downloadError}</p>}
          <ul style={{ fontSize: 12, lineHeight: 1.5, paddingLeft: 20 }}>
            {preview.warnings.map(warning => <li key={warning}>{warning}</li>)}
          </ul>
        </>
      ) : <p role="status">{preview.reason}</p>}
    </section>
  );
}
