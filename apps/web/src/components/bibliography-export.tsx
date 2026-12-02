"use client";

import { useState } from "react";
import type { AcademicWork } from "@/lib/academic";
import { exportBibliography, type BibliographyFormat } from "@/lib/bibliography";
import { bibliographyArtifact } from "@/lib/citation-download";
import { downloadTextArtifact } from "@/lib/browser-download";

export function BibliographyExport({ works }: { works: AcademicWork[] }) {
  const [format, setFormat] = useState<BibliographyFormat>("bibtex");
  const [error, setError] = useState<string | null>(null);

  function download() {
    setError(null);
    try {
      const output = exportBibliography(works, format);
      if (!output) { setError("No usable bibliographic records."); return; }
      downloadTextArtifact(bibliographyArtifact(output, format));
    } catch {
      setError("Bibliography export could not be completed.");
    }
  }

  return (
    <section className="card panel-pad" aria-labelledby="bibliography-export-title" style={{ marginBottom: 12 }}>
      <h3 className="small-title" id="bibliography-export-title">Export bibliography</h3>
      <p className="small-sub">Export current search results as partial metadata. Duplicate identifiers are removed. Available journal details are included; missing metadata and DOI verification status are not inferred; review imported references before citing.</p>
      <label className="field-label" htmlFor="bibliography-format">Reference format</label>
      <select className="field" id="bibliography-format" value={format} onChange={event => setFormat(event.target.value === "ris" ? "ris" : "bibtex")}>
        <option value="bibtex">BibTeX (.bib)</option>
        <option value="ris">RIS (.ris)</option>
      </select>
      <button type="button" className="primary-btn" onClick={download} style={{ marginTop: 12 }}>Download current results</button>
      {error && <p role="alert">{error}</p>}
    </section>
  );
}
