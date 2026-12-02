"""Independent standard-library ZIP and XML parsing of synthetic browser downloads.

Checks use explicit failures rather than `assert`, so they still run when
Python is started with -O or PYTHONOPTIMIZE is set.
"""
import sys
import xml.etree.ElementTree as ET
import zipfile

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
expected = {
    "[Content_Types].xml", "_rels/.rels", "word/document.xml",
    "word/_rels/document.xml.rels", "word/numbering.xml",
}


def check(condition: object, message: str) -> None:
    if not condition:
        sys.exit("DOCX validation failed: " + message)


with zipfile.ZipFile(sys.argv[1]) as archive:
    check(set(archive.namelist()) == expected, "unexpected package parts " + repr(archive.namelist()))
    check(len(archive.namelist()) == len(expected), "duplicate package parts")
    check(archive.testzip() is None, "CRC mismatch")
    roots = {name: ET.fromstring(archive.read(name)) for name in expected}
    for name, root in roots.items():
        check(all(node.get("TargetMode") != "External" for node in root.iter()),
              "external relationship in " + name)
    document = roots["word/document.xml"]
    text = "".join(node.text or "" for node in document.findall(".//w:t", W))
    check("Synthetic browser acceptance study" in text, "title missing")
    check("10.1234/synthetic-acceptance" in text, "DOI missing")
    check(document.findall(".//w:ind", W), "hanging indent missing")
    if sys.argv[2] == "apa7-docx":
        check(document.findall(".//w:i", W), "APA italics missing")
        check(not document.findall(".//w:numPr", W), "APA must not be numbered")
    else:
        check(document.findall(".//w:numPr", W), "Vancouver numbering missing")
        check(roots["word/numbering.xml"].findall(".//w:numFmt", W), "numbering format missing")
