/** Synthetic loopback-only backend for browser acceptance. Never a live provider. */
import { createServer } from "node:http";

const first = "11111111-1111-4111-8111-111111111111";
const second = "22222222-2222-4222-8222-222222222222";
const projects = [first, second].map((id, i) => ({
  id, title: "Synthetic project " + (i + 1), domain: "academic", created_at: "2026-01-01T00:00:00Z",
}));
const doi = "10.1234/synthetic-acceptance";
const title = "Synthetic browser acceptance study";
const records = new Map(projects.map(p => [p.id, new Map()]));
const histories = new Map(projects.map(p => [p.id, new Map()]));

function json(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json", "Cache-Control": "no-store" });
  res.end(JSON.stringify(body));
}

createServer(async (req, res) => {
  const url = new URL(req.url, "http://127.0.0.1");
  if (url.pathname === "/health") return json(res, 200, { status: "ok" });
  if (url.pathname === "/api/v1/projects" && req.method === "GET") return json(res, 200, projects);
  const match = /^\/api\/v1\/projects\/([^/]+)\/citations(?:\/(refresh|history))?$/.exec(url.pathname);
  const entries = match && records.get(match[1]);
  if (!entries) return json(res, 404, { detail: "Not found" });
  const history = histories.get(match[1]);
  const action = match[2];
  if (action === "history" && req.method === "GET") {
    const selected = url.searchParams.get("doi");
    return entries.has(selected) ? json(res, 200, history.get(selected) || []) : json(res, 404, { detail: "Not found" });
  }
  if (!action && req.method === "GET") return json(res, 200, [...entries.values()]);
  if (!action && req.method === "DELETE") {
    if (!entries.delete(url.searchParams.get("doi"))) return json(res, 404, { detail: "Not found" });
    history.delete(url.searchParams.get("doi"));
    res.writeHead(204); return res.end();
  }
  if (req.method !== "POST") return json(res, 405, { detail: "Method not allowed" });
  try {
    let body = "";
    for await (const chunk of req) {
      body += chunk;
      if (body.length > 2048) return json(res, 413, { detail: "Too large" });
    }
    const data = JSON.parse(body);
    if (data.doi !== doi || data.expected_title !== title) return json(res, 422, { detail: "Synthetic identity mismatch" });
    if (action === "refresh") {
      const current = entries.get(doi);
      if (!current) return json(res, 404, { detail: "Not found" });
      if (data.expected_revision !== current.revision || data.expected_verified_at !== current.verified_at) {
        return json(res, 409, { detail: "Citation changed" });
      }
      if (current.revision === 1) {
        history.set(doi, [current]);
        entries.set(doi, { ...current, revision: 2, volume: "13", verified_at: "2026-01-01T00:00:01.123456Z" });
      }
      return json(res, 200, entries.get(doi));
    }
    if (action) return json(res, 405, { detail: "Method not allowed" });
    if (!entries.has(doi)) entries.set(doi, {
      project_id: match[1], doi, title, publication_year: 2025,
      authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
      revision: 1, verified_at: "2026-01-01T00:00:00.123456Z", publication_type: "journal-article",
      journal: "Synthetic Journal", volume: "12", issue: "3", pages: "10–15", article_number: null,
    });
    return json(res, 200, entries.get(doi));
  } catch {
    return json(res, 400, { detail: "Invalid fixture request" });
  }
}).listen(18101, "127.0.0.1");
