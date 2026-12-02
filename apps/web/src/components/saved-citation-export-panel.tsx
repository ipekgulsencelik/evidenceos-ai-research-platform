"use client";

import { useState } from "react";
import { downloadTextArtifact, downloadDocxArtifact } from "@/lib/browser-download";
import { exportSavedCitations, exportSavedDocx, type SavedExportFormat } from "@/lib/saved-citation-export";
import type { SavedCitation } from "@/lib/saved-citations";
import { COLLECTION_LIMIT } from "@/lib/citation-collection";

type ExportChoice = SavedExportFormat | "apa7-docx" | "vancouver-docx";
const formats: readonly { value: ExportChoice; label: string }[] = [
  { value: "apa7-txt", label: "APA 7 draft (.txt)" },
  { value: "apa7-html", label: "APA 7 formatted draft (.html)" },
  { value: "vancouver-txt", label: "Vancouver draft (.txt)" },
  { value: "vancouver-html", label: "Vancouver formatted draft (.html)" },
  { value: "apa7-docx", label: "APA 7 Word draft (.docx)" },
  { value: "vancouver-docx", label: "Vancouver Word draft (.docx)" },
  { value: "bibtex", label: "BibTeX (.bib)" },
  { value: "ris", label: "RIS (.ris)" },
];

export function SavedCitationExportPanel({ projectId, entries }: { projectId: string; entries: readonly SavedCitation[] }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [format, setFormat] = useState<ExportChoice>("apa7-html");
  const [error, setError] = useState("");
  const active = selected.flatMap(doi => entries.filter(entry => entry.doi === doi));
  function toggle(doi: string) {
    setError("");
    setSelected(previous => {
      const valid = previous.filter(id => entries.some(entry => entry.doi === id));
      return valid.includes(doi) ? valid.filter(id => id !== doi)
        : valid.length >= COLLECTION_LIMIT ? valid : [...valid, doi];
    });
  }
  function download() {
    setError("");
    try {
      if (format === "apa7-docx" || format === "vancouver-docx") {
        downloadDocxArtifact(exportSavedDocx(projectId, active, format === "apa7-docx" ? "apa7" : "vancouver"));
      } else downloadTextArtifact(exportSavedCitations(projectId, active, format));
    }
    catch (cause) { setError(cause instanceof Error ? cause.message : "Export failed."); }
  }
  return (
    <section aria-label="Export saved citations" style={{ marginTop: 16 }}>
      <h4>Export saved citations</h4>
      <p className="small-sub">Select up to 25 references. Vancouver follows selection order; APA uses approximate alphabetical order. Review all outputs. No provider request is made.</p>
      <div style={{ maxHeight: 220, overflowY: "auto" }}>
        {entries.map(entry => <label key={entry.doi} style={{ display: "block", overflowWrap: "anywhere", marginBottom: 6 }}>
          <input type="checkbox" checked={active.some(c => c.doi === entry.doi)}
            disabled={active.length >= COLLECTION_LIMIT && !active.some(c => c.doi === entry.doi)}
            onChange={() => toggle(entry.doi)} /> {entry.title} ({entry.doi})
        </label>)}
      </div>
      <p role="status">{active.length}/{COLLECTION_LIMIT} selected</p>
      <button type="button" className="link-btn" onClick={() => { setSelected([]); setError(""); }}>Clear selection</button>
      <label>Export format<select className="field" value={format} onChange={e => {
        const option = formats.find(f => f.value === e.target.value);
        if (option) setFormat(option.value);
        setError("");
      }}>{formats.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}</select></label>
      <button type="button" className="primary-btn" disabled={!active.length} onClick={download}>Download selected references</button>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
