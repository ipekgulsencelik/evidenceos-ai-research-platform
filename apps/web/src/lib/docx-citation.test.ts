import test from "node:test";
import assert from "node:assert/strict";
import { storedZip } from "./stored-zip";
import { exportSavedDocx } from "./saved-citation-export";
import type { SavedCitation } from "./saved-citations";

const project = "11111111-1111-4111-8111-111111111111";
const entry: SavedCitation = {
  project_id: project, doi: "10.1234/example", title: "Health & <script>research</script>",
  publication_year: 2025, authors: [{ given_name: "Ada", family_name: "Example", literal_name: null, orcid: null }],
  verified_at: "2026-12-02T10:00:00Z", publication_type: "journal-article",
  journal: "Example Journal", volume: "12", issue: "3", pages: "e10–e15",
};

/** Read the central directory and local headers independently of the writer. */
function unpack(bytes: Uint8Array): Map<string, string> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const u16 = (n: number) => view.getUint16(n, true);
  const u32 = (n: number) => view.getUint32(n, true);
  const decoder = new TextDecoder();
  const end = bytes.length - 22;
  assert.equal(u32(end), 0x06054b50);
  const count = u16(end + 10), start = u32(end + 16);
  let pos = start;
  const result = new Map<string, string>();
  for (let i = 0; i < count; i++) {
    assert.equal(u32(pos), 0x02014b50);
    assert.equal(u16(pos + 10), 0);
    const length = u16(pos + 28), size = u32(pos + 24), offset = u32(pos + 42);
    const name = decoder.decode(bytes.subarray(pos + 46, pos + 46 + length));
    assert.equal(u32(offset), 0x04034b50);
    assert.equal(u32(offset + 14), u32(pos + 16));
    assert.equal(u32(offset + 22), size);
    assert.equal(decoder.decode(bytes.subarray(offset + 30, offset + 30 + u16(offset + 26))), name);
    const dataStart = offset + 30 + u16(offset + 26) + u16(offset + 28);
    result.set(name, decoder.decode(bytes.subarray(dataStart, dataStart + size)));
    pos += 46 + length + u16(pos + 30) + u16(pos + 32);
  }
  assert.equal(pos, end);
  assert.equal(pos - start, u32(end + 12));
  return result;
}

test("ZIP records contain a known CRC and respect package limits", () => {
  const bytes = storedZip({ "test.xml": "123456789" });
  assert.equal(new DataView(bytes.buffer).getUint32(14, true), 0xcbf43926);
  assert.equal(unpack(bytes).get("test.xml"), "123456789");
  assert.throws(() => storedZip({ "../bad": "x" }), /part name/);
  assert.throws(() => storedZip({ "large.xml": "x".repeat(4 * 1024 * 1024) }), /4 MiB/);
});

test("native APA DOCX contains five static parts, italic runs and escaped text", () => {
  const artifact = exportSavedDocx(project, [entry], "apa7");
  assert.match(artifact.filename, /\.docx$/);
  assert.equal(artifact.mimeType, "application/vnd.openxmlformats-officedocument.wordprocessingml.document");
  const parts = unpack(artifact.bytes);
  assert.deepEqual([...parts.keys()].sort(), ["[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels", "word/document.xml", "word/numbering.xml"].sort());
  const xml = parts.get("word/document.xml")!;
  assert.match(xml, /<w:i\/><w:iCs\/>.*?<w:t xml:space="preserve">Example Journal, 12<\/w:t>/);
  assert.match(xml, /w:hanging="720"/);
  assert.match(xml, /w:line="480"/);
  assert.match(xml, /Health &amp; &lt;script&gt;research&lt;\/script&gt;/);
  assert.ok(!xml.includes("<script>"));
  assert.ok(!xml.includes("<w:numPr>"));
  assert.match(xml, /Review notes/);
  assert.deepEqual(artifact.bytes, exportSavedDocx(project, [entry], "apa7").bytes);
  for (const part of parts.values()) assert.ok(!part.includes('TargetMode="External"'));
});

test("Vancouver uses native numbering and selection order", () => {
  const first = { ...entry, title: "Second selection example", doi: "10.1234/second" };
  const parts = unpack(exportSavedDocx(project, [first, entry], "vancouver").bytes);
  const xml = parts.get("word/document.xml")!;
  assert.equal(xml.match(/<w:numPr>/g)?.length, 2);
  assert.ok(xml.indexOf(first.title) < xml.indexOf("Health &amp;"));
  assert.ok(!xml.includes("<w:i/>"));
  assert.match(parts.get("word/numbering.xml")!, /w:numFmt w:val="decimal"/);
});

test("DOCX inherits project, duplicate and incomplete-metadata checks", () => {
  assert.throws(() => exportSavedDocx("22222222-2222-4222-8222-222222222222", [entry], "apa7"));
  assert.throws(() => exportSavedDocx(project, [entry, entry], "apa7"));
  assert.throws(() => exportSavedDocx(project, [{ ...entry, journal: null }], "apa7"), /metadata/);
});
