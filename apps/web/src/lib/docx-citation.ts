/** Native WordprocessingML reference drafts. Only static package parts and escaped text. */
import { COLLECTION_LIMIT, orderCitations, type CitationEntry } from "./citation-collection";
import type { CitationSpan, JournalCitationStyle } from "./journal-citation";
import { storedZip } from "./stored-zip";
import { assertDraftRenderBudget } from "./export-budget";

export interface DocxArtifact {
  readonly filename: string;
  readonly bytes: Uint8Array<ArrayBuffer>;
  readonly mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document";
}

const declaration = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>';
const word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const packageRel = "http://schemas.openxmlformats.org/package/2006/relationships";

function escapeXml(value: string): string {
  // XML 1.0 excludes most control characters, lone surrogates and U+FFFE/FFFF.
  // Unicode regex mode preserves valid surrogate pairs without per-character arrays.
  return value.replace(/[&<>"\x27\u0000-\u0008\u000b\u000c\u000e-\u001f\ud800-\udfff\ufffe\uffff]/gu, c => {
    switch (c) {
      case "&": return "&amp;";
      case "<": return "&lt;";
      case ">": return "&gt;";
      case '"': return "&quot;";
      case "'": return "&apos;";
      default: return "\ufffd";
    }
  });
}

function run(span: CitationSpan, italic = false, bold = false): string {
  return "<w:r><w:rPr>" +
    '<w:rFonts w:ascii="Times New Roman" w:hAnsi="Times New Roman"/>' +
    (bold ? "<w:b/>" : "") + (italic ? "<w:i/><w:iCs/>" : "") +
    '<w:sz w:val="24"/><w:szCs w:val="24"/></w:rPr>' +
    '<w:t xml:space="preserve">' + escapeXml(span.text) + "</w:t></w:r>";
}

function paragraph(text: string, bold = false): string {
  return '<w:p><w:pPr><w:spacing w:after="120"/></w:pPr>' + run({ text }, false, bold) + "</w:p>";
}

const numbering = declaration + '<w:numbering xmlns:w="' + word + '">' +
  '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="singleLevel"/>' +
  '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/>' +
  '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>' +
  '<w:pPr><w:tabs><w:tab w:val="num" w:pos="720"/></w:tabs>' +
  '<w:ind w:left="720" w:hanging="720"/></w:pPr></w:lvl></w:abstractNum>' +
  '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>';

export function docxCollectionArtifact(entries: readonly CitationEntry[], style: JournalCitationStyle): DocxArtifact {
  if (style !== "apa7" && style !== "vancouver") throw new Error("Unsupported citation style.");
  if (!entries.length || entries.length > COLLECTION_LIMIT || new Set(entries.map(e => e.doi)).size !== entries.length) {
    throw new Error("A collection of 1–25 unique references is required.");
  }
  assertDraftRenderBudget(entries, style);
  const ordered = orderCitations(entries, style);
  const references = ordered.map(entry => {
    const number = style === "vancouver" ? '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>' : "";
    return "<w:p><w:pPr>" + number +
      '<w:spacing w:after="0" w:line="480" w:lineRule="auto"/>' +
      '<w:ind w:left="720" w:hanging="720"/></w:pPr>' +
      entry.spans[style].map(span => run(span, style === "apa7" && span.italic === true)).join("") + "</w:p>";
  }).join("");
  const notes = ordered.map(entry => paragraph(entry.doi, true) +
    entry.warnings[style].map(warning => paragraph(warning)).join("")).join("");
  const document = declaration + '<w:document xmlns:w="' + word + '"><w:body>' +
    paragraph("Reference list draft — manual review required", true) +
    paragraph(style === "apa7" ? "Approximate alphabetical order; review author ordering and year suffixes." :
      "Numbered by selection order; reconcile with first appearance in your manuscript.") +
    references + paragraph("Review notes", true) + notes +
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>' +
    "</w:body></w:document>";
  const parts = {
    "[Content_Types].xml": declaration +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>' +
      '<Override PartName="/word/numbering.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"/>' +
      "</Types>",
    "_rels/.rels": declaration + '<Relationships xmlns="' + packageRel + '">' +
      '<Relationship Id="rId1" Type="' + rel + '/officeDocument" Target="word/document.xml"/></Relationships>',
    "word/document.xml": document,
    "word/_rels/document.xml.rels": declaration + '<Relationships xmlns="' + packageRel + '">' +
      '<Relationship Id="rId1" Type="' + rel + '/numbering" Target="numbering.xml"/></Relationships>',
    "word/numbering.xml": numbering,
  };
  return {
    filename: "evidenceos-" + style + "-reference-list-draft.docx",
    mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    bytes: storedZip(parts),
  };
}
