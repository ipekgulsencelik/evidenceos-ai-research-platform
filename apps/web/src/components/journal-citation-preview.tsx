"use client";

import { useState } from "react";
import type { AcademicWork, CitationCheck } from "@/lib/academic";
import { previewJournalCitation, type JournalCitationStyle } from "@/lib/journal-citation";

export function JournalCitationPreviewPanel({ work, check }: { work: AcademicWork; check: CitationCheck }) {
  const [style, setStyle] = useState<JournalCitationStyle>("apa7");
  const preview = previewJournalCitation(work, check, style);
  return (
    <section aria-label="Journal citation draft" style={{ marginTop: 16 }}>
      <h3 className="small-title">Journal citation draft</h3>
      <label>
        Reference style
        <select value={style} onChange={event => setStyle(event.target.value === "vancouver" ? "vancouver" : "apa7")}>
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
          <ul style={{ fontSize: 12, lineHeight: 1.5, paddingLeft: 20 }}>
            {preview.warnings.map(warning => <li key={warning}>{warning}</li>)}
          </ul>
        </>
      ) : <p role="status">{preview.reason}</p>}
    </section>
  );
}
