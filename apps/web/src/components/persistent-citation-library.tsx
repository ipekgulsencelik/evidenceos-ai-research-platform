"use client";

import { useEffect, useState, type FormEvent } from "react";
import { CitationRevisionPanel } from "@/components/citation-revision-panel";
import { SavedCitationExportPanel } from "@/components/saved-citation-export-panel";
import { isResearchProject, type ResearchProject } from "@/lib/workspace";
import { filterSavedCitations, isSavedCitation, isSavedCitationList, parseSavedCitationRequest, parseRefreshCitationRequest, isRefreshResponse, isVersionedCitation, type VersionedCitation, type SavedCitation } from "@/lib/saved-citations";

async function read(response: Response): Promise<unknown> {
  const payload: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = payload && typeof payload === "object" && "detail" in payload && typeof payload.detail === "string" ? payload.detail : "Citation library request failed.";
    throw new Error(detail);
  }
  return payload;
}

interface Candidate { doi: string; title: string }

export function PersistentCitationLibrary({ candidate }: { candidate: Candidate | null }) {
  const [projects, setProjects] = useState<ResearchProject[]>([]);
  const [projectId, setProjectId] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    void (async () => {
      try {
        const payload = await read(await fetch("/api/projects", { cache: "no-store", signal: controller.signal }));
        if (!Array.isArray(payload) || !payload.every(isResearchProject)) throw new Error("Unexpected project list.");
        if (!controller.signal.aborted) setProjects(payload.filter(p => p.domain === "academic"));
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load projects.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    })();
    return () => controller.abort();
  }, []);
  return (
    <section className="card panel-pad" aria-label="Persistent citation library" style={{ marginTop: 12 }}>
      <h3 className="small-title">Persistent citation library</h3>
      <p className="small-sub">Save Crossref-verified bibliographic identities to a research project. This is separate from the temporary formatted reference collection.</p>
      <label>Destination project
        <select className="field" value={projectId} onChange={e => setProjectId(e.target.value)} disabled={loading}>
          <option value="">Choose a project</option>
          {projects.map(project => <option key={project.id} value={project.id}>{project.title}</option>)}
        </select>
      </label>
      {loading && <p role="status">Loading projects…</p>}
      {error && <p role="alert">{error}</p>}
      {!loading && !error && !projects.length && <p>Create an academic project in the research workspace first.</p>}
      {projectId && <ProjectCitations key={projectId} projectId={projectId} candidate={candidate} />}
    </section>
  );
}

function ProjectCitations({ projectId, candidate }: { projectId: string; candidate: Candidate | null }) {
  const [entries, setEntries] = useState<SavedCitation[]>([]);
  const [doi, setDoi] = useState("");
  const [title, setTitle] = useState("");
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [reload, setReload] = useState(0);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmDoi, setConfirmDoi] = useState<string | null>(null);
  const url = "/api/projects/" + projectId + "/citations";

  useEffect(() => {
    const controller = new AbortController();
    setBusy(true);
    setLoaded(false);
    setEntries([]);
    setError("");
    void (async () => {
      try {
        const payload = await read(await fetch(url, { cache: "no-store", signal: controller.signal }));
        if (!isSavedCitationList(payload, projectId)) throw new Error("Unexpected project citation list.");
        if (!controller.signal.aborted) { setEntries(payload); setLoaded(true); }
      } catch (failure) {
        if (!controller.signal.aborted) setError(failure instanceof Error ? failure.message : "Unable to load citations.");
      } finally {
        if (!controller.signal.aborted) setBusy(false);
      }
    })();
    return () => controller.abort();
  }, [url, projectId, reload]);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || !loaded) return;
    const body = parseSavedCitationRequest({ doi, expected_title: title });
    if (!body) { setError("Enter a valid DOI and the exact publication title."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      const payload = await read(await fetch(url, { method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }));
      if (!isSavedCitation(payload, projectId) || payload.doi !== body.doi) throw new Error("Unexpected saved citation.");
      setEntries(prev => [payload, ...prev.filter(c => c.doi !== payload.doi)]);
      setNotice("Citation saved. Existing snapshots are not overwritten.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to save citation.");
    } finally { setBusy(false); }
  }

  async function refresh(entry: VersionedCitation, expectedTitle: string) {
    if (busy || !loaded) return;
    const body = parseRefreshCitationRequest({
      doi: entry.doi, expected_title: expectedTitle,
      expected_revision: entry.revision, expected_verified_at: entry.verified_at,
    });
    if (!body) { setError("Enter the exact title and reload saved citations if necessary."); return; }
    setBusy(true); setError(""); setNotice("");
    try {
      const response = await fetch(url + "/refresh", { method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      if (response.status === 409) {
        setNotice("Refresh conflict. Reload saved citations to review the current revision or revision limit.");
        return;
      }
      const payload = await read(response);
      if (!isRefreshResponse(payload, projectId, body)) throw new Error("Unexpected citation refresh response.");
      setEntries(previous => previous.map(c => c.doi === payload.doi ? payload : c));
      setNotice(payload.revision === entry.revision ? "No metadata change." : "Metadata refreshed. Previous revision archived.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to refresh citation.");
    } finally { setBusy(false); }
  }

  async function remove(id: string) {
    if (busy || !loaded) return;
    setBusy(true); setError(""); setNotice(""); setConfirmDoi(null);
    try {
      const response = await fetch(url + "?" + new URLSearchParams({ doi: id }), { method: "DELETE", cache: "no-store" });
      if (response.status !== 204) { await read(response); throw new Error("Unexpected delete response."); }
      setEntries(prev => prev.filter(c => c.doi !== id));
      setNotice("Citation removed from this project.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Unable to remove citation.");
    } finally { setBusy(false); }
  }
  const shown = filterSavedCitations(entries, query);
  return (
    <div style={{ marginTop: 12 }}>
      <p className="small-sub">Up to 100 saved identities. READ is required to list; WRITE is required to save, refresh or delete. Metadata is not proof of a scientific claim.</p>
      <button className="link-btn" type="button" disabled={busy} onClick={() => { setNotice(""); setConfirmDoi(null); setReload(n => n + 1); }}>Reload saved citations</button>
      {busy && <p role="status">Working…</p>}
      {error && <p role="alert">{error}</p>}
      {notice && <p role="status">{notice}</p>}
      {loaded && <>
        <form onSubmit={save}>
          {candidate && <button type="button" className="link-btn" disabled={busy} onClick={() => { setDoi(candidate.doi); setTitle(candidate.title); }}>Use selected verified article</button>}
          <label>DOI<input className="field" value={doi} onChange={e => setDoi(e.target.value)} required maxLength={300} disabled={busy} /></label>
          <label>Exact publication title<textarea className="field" value={title} onChange={e => setTitle(e.target.value)} required maxLength={500} disabled={busy} rows={3} /></label>
          <button className="primary-btn" type="submit" disabled={busy}>Verify and save to project</button>
        </form>
        <label>Search saved citations<input className="field" type="search" maxLength={120} value={query} onChange={e => setQuery(e.target.value)} /></label>
        <p role="status">{shown.length} of {entries.length} saved citations</p>
        <ul style={{ paddingLeft: 18 }}>
          {shown.map(entry => <li key={entry.doi} style={{ marginBottom: 12, overflowWrap: "anywhere" }}>
            <strong>{entry.title}</strong><div>{entry.publication_year ?? "Year unavailable"} · {entry.doi}</div>
            <div>{entry.authors.slice(0, 3).map(a => a.literal_name ?? [a.given_name, a.family_name].filter(Boolean).join(" ")).join(", ")}{entry.authors.length > 3 ? " et al." : ""}</div>
            <div>{[entry.publication_type, entry.journal, entry.volume && "Vol. " + entry.volume, entry.issue && "Issue " + entry.issue, entry.pages && "Pages " + entry.pages, entry.article_number && "Article " + entry.article_number].filter(Boolean).join(" · ") || "Extended publication metadata unavailable"}</div>
            {isVersionedCitation(entry, projectId) && <CitationRevisionPanel
              key={entry.revision + ":" + entry.verified_at} entry={entry} busy={busy} onRefresh={refresh} />}
            {confirmDoi === entry.doi ? <div><button className="link-btn" type="button" disabled={busy} onClick={() => void remove(entry.doi)}>Confirm remove</button><button className="link-btn" type="button" onClick={() => setConfirmDoi(null)}>Cancel</button></div>
              : <button className="link-btn" type="button" disabled={busy} aria-label={"Remove " + entry.title} onClick={() => setConfirmDoi(entry.doi)}>Remove</button>}
          </li>)}
        </ul>
        {!busy && entries.length > 0 && <SavedCitationExportPanel key={entries.map(entry => entry.doi).join("\u001f")} projectId={projectId} entries={entries} />}
      </>}
    </div>
  );
}
