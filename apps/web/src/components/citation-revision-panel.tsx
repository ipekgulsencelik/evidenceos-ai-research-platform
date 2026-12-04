"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { isCitationHistory, type VersionedCitation } from "@/lib/saved-citations";

function metadata(entry: VersionedCitation): Record<string, string> {
  return {
    Title: entry.title,
    Authors: entry.authors.map(a => a.literal_name ?? [a.given_name, a.family_name].filter(Boolean).join(" "))
      .map((name, i) => name + (entry.authors[i].orcid ? " (" + entry.authors[i].orcid + ")" : "")).join("; "),
    Year: String(entry.publication_year ?? "Unavailable"),
    "Publication type": entry.publication_type ?? "Unavailable",
    Journal: entry.journal ?? "Unavailable",
    Volume: entry.volume ?? "Unavailable",
    Issue: entry.issue ?? "Unavailable",
    Pages: entry.pages ?? "Unavailable",
    "Article number": entry.article_number ?? "Unavailable",
  };
}

export function CitationRevisionPanel({ entry, busy, onRefresh }: {
  entry: VersionedCitation;
  busy: boolean;
  onRefresh: (entry: VersionedCitation, title: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(entry.title);
  const [history, setHistory] = useState<VersionedCitation[] | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function loadHistory() {
    if (loading || busy) return;
    controller.current?.abort();
    const active = new AbortController();
    controller.current = active;
    setLoading(true); setError(""); setHistory(null);
    try {
      const response = await fetch("/api/projects/" + entry.project_id + "/citations/history?" +
        new URLSearchParams({ doi: entry.doi }), { cache: "no-store", signal: active.signal });
      const payload: unknown = await response.json().catch(() => null);
      if (!response.ok) throw new Error("Unable to load citation history.");
      if (!isCitationHistory(payload, entry.project_id, entry.doi) || payload.length !== entry.revision - 1) {
        throw new Error("Citation history changed. Reload saved citations before comparing.");
      }
      if (!active.signal.aborted) setHistory(payload);
    } catch (cause) {
      if (!active.signal.aborted) setError(cause instanceof Error ? cause.message : "Unable to load history.");
    } finally {
      if (!active.signal.aborted) setLoading(false);
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy && !loading && title.trim()) void onRefresh(entry, title);
  }

  return <section aria-label={"Metadata revisions for " + entry.title} style={{ marginTop: 8 }}>
    <p>Current revision: {entry.revision} · Verified: {entry.verified_at}</p>
    <button className="link-btn" type="button" disabled={busy} aria-expanded={open} onClick={() => setOpen(v => !v)}>
      {open ? "Hide metadata revisions" : "Manage metadata revisions"}
    </button>
    {open && <>
      <p className="small-sub">Refresh requires WRITE access and a new Crossref verification. Changed metadata archives the previous version. No change creates no revision.</p>
      <form onSubmit={submit}>
        <label>Exact title for refresh<input className="field" value={title} required maxLength={500}
          disabled={busy || loading} onChange={event => setTitle(event.target.value)} /></label>
        <button className="primary-btn" type="submit" disabled={busy || loading || !title.trim()}>Verify and refresh metadata</button>
      </form>
      <button className="link-btn" type="button" disabled={busy || loading} onClick={() => void loadHistory()}>Load revision history</button>
      {loading && <p role="status">Loading revision history…</p>}
      {error && <p role="alert">{error}</p>}
      {history && (history.length === 0 ? <p>No archived revisions.</p> :
        <div>{history.map(previous => {
          const before = metadata(previous), after = metadata(entry);
          const changed = Object.keys(before).filter(field => before[field] !== after[field]);
          return <details key={previous.revision}>
            <summary>Revision {previous.revision} · {previous.verified_at}</summary>
            <p>Compared with current revision {entry.revision}.</p>
            {changed.length === 0 ? <p>No differing display fields.</p> : <dl>{changed.map(field =>
              <div key={field} style={{ marginBottom: 8 }}>
                <dt><strong>{field}</strong></dt>
                <dd>Previous: {before[field]}</dd><dd>Current: {after[field]}</dd>
              </div>)}</dl>}
          </details>;
        })}</div>)}
    </>}
  </section>;
}
