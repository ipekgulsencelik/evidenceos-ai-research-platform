"""Independent standard-library ZIP and XML parsing of synthetic browser downloads."""
import sys
import xml.etree.ElementTree as ET
import zipfile

W = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
expected = {
    "[Content_Types].xml", "_rels/.rels", "word/document.xml",
    "word/_rels/document.xml.rels", "word/numbering.xml",
}

with zipfile.ZipFile(sys.argv[1]) as archive:
    assert set(archive.namelist()) == expected
    assert len(archive.namelist()) == len(expected)
    assert archive.testzip() is None
    roots = {name: ET.fromstring(archive.read(name)) for name in expected}
    for root in roots.values():
        assert all(node.get("TargetMode") != "External" for node in root.iter())
    document = roots["word/document.xml"]
    text = "".join(node.text or "" for node in document.findall(".//w:t", W))
    assert "Synthetic browser acceptance study" in text
    assert "10.1234/synthetic-acceptance" in text
    assert document.findall(".//w:ind", W)
    if sys.argv[2] == "apa7-docx":
        assert document.findall(".//w:i", W)
        assert not document.findall(".//w:numPr", W)
    else:
        assert document.findall(".//w:numPr", W)
        assert roots["word/numbering.xml"].findall(".//w:numFmt", W)
