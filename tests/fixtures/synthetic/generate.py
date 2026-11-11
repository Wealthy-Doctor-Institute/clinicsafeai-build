"""Synthetic test files with a gold list of the identifiers seeded in them (milestone M2).

Every value is invented. The files are built in memory; nothing is committed as a binary. Each
fixture lists where every seeded identifier sits (body, table, header, footer, footnote, comment,
tracked change, properties), so tests can check that the adapter reads it and that the privacy
engine removes it. Identifiers are written in labelled forms ("MRN: 4482913") that the rules
detector finds without model files.

    python tests/fixtures/synthetic/generate.py --out <folder outside the repository>
"""

from __future__ import annotations

import argparse
import io
import json
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr


@dataclass
class Fixture:
    name: str
    data: bytes
    gold: list[dict] = field(default_factory=list)      # {"value", "category", "where", "hidden"}

    def values(self, where: str | None = None) -> list[str]:
        return [g["value"] for g in self.gold if where is None or g["where"] == where]


def _gold(value: str, category: str, where: str, hidden: bool = False) -> dict:
    return {"value": value, "category": category, "where": where, "hidden": hidden}


# -- TXT -----------------------------------------------------------------------------------------
TXT_NOTE = (
    "Patient: Maria Gonzalez  MRN: 4482913\n"
    "DOB: 03/14/1961  Phone: (419) 555-0182\n"
    "\n"
    "Assessment: seropositive RA; methotrexate 15 mg weekly.\n"
    "Plan: recheck CBC and LFTs in 8 weeks.\n"
    "\n"
    "Email: maria.gonzalez@example.org\n"
)
TXT_GOLD = [
    _gold("Maria Gonzalez", "PATIENT", "body"), _gold("4482913", "MRN", "body"),
    _gold("03/14/1961", "DATE", "body"), _gold("(419) 555-0182", "PHONE", "body"),
    _gold("maria.gonzalez@example.org", "EMAIL", "body"),
]


def txt_note(encoding: str = "utf-8") -> Fixture:
    return Fixture("note.txt", TXT_NOTE.encode(encoding), list(TXT_GOLD))


def txt_cp1252() -> Fixture:
    """Saved as Windows-1252: an accented letter, a curly apostrophe and a dash that are not valid UTF-8."""
    text = "Patient: Owen Bradley  MRN: 5519027\n\nAssessment: Sj\u00f6gren\u2019s syndrome \u2013 stable; continue naproxen 500 mg.\n"
    return Fixture("note_cp1252.txt", text.encode("cp1252"),
                   [_gold("Owen Bradley", "PATIENT", "body"), _gold("5519027", "MRN", "body")])


# -- CSV -----------------------------------------------------------------------------------------
CSV_ROWS = [
    ["MRN", "Name", "DOB", "Phone", "Email", "Address", "Member ID", "Diagnosis", "Notes"],
    ["4482913", "Maria Gonzalez", "03/14/1961", "(419) 555-0182", "maria.gonzalez@example.org",
     "1420 Linden Avenue", "XKP884213907", "Rheumatoid arthritis", "Methotrexate 15 mg weekly"],
    ["5519027", "Owen Bradley", "11/02/1948", "(567) 555-0143", "owen.bradley@example.org",
     "88 Harbor Road, Apt 4", "ZQT551209344", "Gout", "Call back at (567) 555-0177 about allopurinol"],
]


def csv_table(delimiter: str = ",") -> Fixture:
    def cell(value: str) -> str:
        return '"' + value.replace('"', '""') + '"' if any(ch in value for ch in ',;"\n') else value
    text = "".join(delimiter.join(cell(v) for v in row) + "\r\n" for row in CSV_ROWS)
    gold = []
    categories = ["MRN", "PATIENT", "DATE", "PHONE", "EMAIL", "STREET", "HEALTH_PLAN"]
    for row in CSV_ROWS[1:]:
        gold += [_gold(value, category, "column") for value, category in zip(row, categories)]
    gold.append(_gold("(567) 555-0177", "PHONE", "free_text"))
    return Fixture("patients.csv", text.encode("utf-8"), gold)


# -- DOCX ----------------------------------------------------------------------------------------
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_ROOT = (f'xmlns:w="{W}" xmlns:r="{R}" '
         'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
         'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
         'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '
         'xmlns:v="urn:schemas-microsoft-com:vml"')
_XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


def run(text: str) -> str:
    return f'<w:r><w:t xml:space="preserve">{escape(text)}</w:t></w:r>'


def para(*content: str) -> str:
    return "<w:p>" + "".join(c if c.startswith("<") else run(c) for c in content) + "</w:p>"


def table(rows: list[list[str]]) -> str:
    return "<w:tbl>" + "".join(
        "<w:tr>" + "".join(f"<w:tc>{para(cell)}</w:tc>" for cell in row) + "</w:tr>" for row in rows) + "</w:tbl>"


def deleted(text: str, author: str) -> str:
    return (f'<w:del w:id="1" w:author={quoteattr(author)} w:date="2026-02-03T09:15:00Z">'
            f'<w:r><w:delText xml:space="preserve">{escape(text)}</w:delText></w:r></w:del>')


def inserted(text: str, author: str) -> str:
    return f'<w:ins w:id="2" w:author={quoteattr(author)} w:date="2026-02-03T09:16:00Z">{run(text)}</w:ins>'


def text_box(text: str) -> str:
    """A text box as Word writes it: the same content in a Choice and in a Fallback branch."""
    box = f"<w:txbxContent>{para(text)}</w:txbxContent>"
    return ("<w:r><mc:AlternateContent>"
            f'<mc:Choice Requires="wps"><w:drawing><wp:docPr id="7" name="Text Box 7" descr="Side note"/>'
            f"<wps:txbx>{box}</wps:txbx></w:drawing></mc:Choice>"
            f"<mc:Fallback><w:pict><v:textbox>{box}</v:textbox></w:pict></mc:Fallback>"
            "</mc:AlternateContent></w:r>")


def story(tag: str, body: str) -> str:
    return f"{_XML}<w:{tag} {_ROOT}>{body}</w:{tag}>"


_CONTENT_TYPES = (
    _XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
    'wordprocessingml.document.main+xml"/></Types>')
_PACKAGE_RELS = (
    _XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
    'officeDocument" Target="word/document.xml"/></Relationships>')


def build_docx(parts: dict[str, str | bytes]) -> bytes:
    """A .docx package from part name -> content. Content types and package relationships are added."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, content in {"[Content_Types].xml": _CONTENT_TYPES, "_rels/.rels": _PACKAGE_RELS, **parts}.items():
            package.writestr(name, content)
    return out.getvalue()


def minimal_docx(*paragraphs: str, **extra_parts: str | bytes) -> bytes:
    body = "".join(para(p) for p in paragraphs)
    return build_docx({"word/document.xml": story("document", f"<w:body>{body}</w:body>"), **extra_parts})


def docx_parts() -> dict[str, str]:
    body = "".join([
        para("Rheumatology follow-up"),
        para("Patient: Maria Gonzalez  MRN: 4482913"),
        table([["Field", "Value"], ["DOB", "DOB: 03/14/1961"], ["Phone", "Phone: (419) 555-0182"]]),
        para("Assessment: seropositive RA; methotrexate 15 mg weekly."),
        para("Pharmacy phone: ", deleted("(419) 555-0111", "Dana Whitfield"), inserted("on file", "Dana Whitfield")),
        para("Plan: recheck CBC in 8 weeks.", text_box("Email: m.gonzalez@example.org")),
        para('<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
             '<w:r><w:instrText xml:space="preserve"> HYPERLINK "mailto:records@example.org" </w:instrText></w:r>'
             '<w:r><w:fldChar w:fldCharType="end"/></w:r>'),
    ])
    return {
        "word/document.xml": story("document", f"<w:body>{body}</w:body>"),
        "word/header1.xml": story("hdr", para("Patient: Maria Gonzalez  DOB: 03/14/1961")),
        "word/footer1.xml": story("ftr", para("Clinic fax line. Email: frontdesk.lakeview@example.org")),
        "word/footnotes.xml": story("footnotes", f'<w:footnote w:id="1">{para("Prior MRN: 5519027")}</w:footnote>'),
        "word/comments.xml": story("comments", (
            '<w:comment w:id="0" w:author="Dana Whitfield" w:initials="DW" w:date="2026-02-03T09:14:00Z">'
            f'{para("Daughter can be reached at Phone: (419) 555-0147")}</w:comment>')),
        "word/_rels/document.xml.rels": (
            _XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId9" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'hyperlink" Target="https://portal.example.org/patients/4482913" TargetMode="External"/>'
            "</Relationships>"),
        "docProps/core.xml": (
            _XML + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
            'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">'
            "<dc:title>Follow-up for MRN: 4482913</dc:title><dc:creator>Alan Reyes</dc:creator>"
            "<cp:lastModifiedBy>Dana Whitfield</cp:lastModifiedBy>"
            "<dcterms:created>2026-02-03T09:00:00Z</dcterms:created></cp:coreProperties>"),
        "docProps/app.xml": (
            _XML + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            "<Application>Synthetic</Application><Pages>1</Pages><Company>Lakeview Rheumatology Associates</Company>"
            "<Manager>Priya Nandakumar</Manager></Properties>"),
    }


DOCX_GOLD = [
    _gold("Maria Gonzalez", "PATIENT", "body"), _gold("4482913", "MRN", "body"),
    _gold("03/14/1961", "DATE", "table"), _gold("(419) 555-0182", "PHONE", "table"),
    _gold("Maria Gonzalez", "PATIENT", "header"), _gold("03/14/1961", "DATE", "header"),
    _gold("frontdesk.lakeview@example.org", "EMAIL", "footer"),
    _gold("5519027", "MRN", "footnote"),
    _gold("m.gonzalez@example.org", "EMAIL", "text_box"),
    _gold("(419) 555-0147", "PHONE", "comment", True),
    _gold("(419) 555-0111", "PHONE", "tracked_change", True),
    _gold("records@example.org", "EMAIL", "field_code", True),
    _gold("https://portal.example.org/patients/4482913", "URL", "link", True),
    _gold("4482913", "MRN", "properties", True),
    _gold("Alan Reyes", "PERSON", "properties", True),
    _gold("Dana Whitfield", "PERSON", "properties", True),
    _gold("Priya Nandakumar", "PERSON", "properties", True),
    _gold("Lakeview Rheumatology Associates", "ORGANIZATION", "properties", True),
]


def docx_note() -> Fixture:
    return Fixture("note.docx", build_docx(docx_parts()), list(DOCX_GOLD))


def docx_with_embedded_object() -> Fixture:
    """A file with a part the adapter cannot read: release must be blocked."""
    parts = docx_parts()
    parts["word/embeddings/oleObject1.bin"] = b"\xd0\xcf\x11\xe0 synthetic embedded object"
    return Fixture("note_embedded.docx", build_docx(parts), list(DOCX_GOLD))


# -- PDF -----------------------------------------------------------------------------------------
def _pdf_string(text: str) -> str:
    return "(" + text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


def text_stream(lines: list[str], invisible: bool = False, top: int = 720) -> str:
    """Page content: one line of text per entry, 18 points apart, in the standard Helvetica font."""
    mode = "3 Tr " if invisible else ""
    rows = " ".join(f"{_pdf_string(line)} Tj 0 -18 Td" if line else "0 -18 Td" for line in lines)
    return f"BT /F1 11 Tf {mode}72 {top} Td {rows} ET"


SCAN_STREAM = "q 612 0 0 792 0 0 cm /Im1 Do Q"            # one picture covering the whole page
LOGO_STREAM = "q 60 0 0 30 500 740 cm /Im1 Do Q"          # a small picture in the corner
OUTLINE_STREAM = " ".join(f"{72 + i * 4} 700 m {74 + i * 4} 712 l S" for i in range(40))   # text drawn as shapes


class PdfBuilder:
    """Writes a small PDF by hand, so the fixtures need no PDF library."""

    def __init__(self) -> None:
        self.objects: list[bytes] = []
        self.pages: list[int] = []
        self.catalog_extra = ""
        self.info = ""
        self.trailer_extra = ""
        self.pages_id = self.add("")                      # filled in by build()
        self.font = self.add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        self.image = self.stream("/Type /XObject /Subtype /Image /Width 2 /Height 2 /ColorSpace /DeviceGray "
                                 "/BitsPerComponent 8", b"\x00\x80\xc0\xff")

    def add(self, body: str | bytes) -> int:
        self.objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(self.objects)

    def stream(self, dictionary: str, data: str | bytes) -> int:
        raw = data.encode("latin-1") if isinstance(data, str) else data
        return self.add(f"<< {dictionary} /Length {len(raw)} >>\nstream\n".encode("latin-1") + raw + b"\nendstream")

    def page(self, content: str, annotations: list[str] | None = None) -> int:
        stream = self.stream("", content)
        annots = ""
        if annotations:
            annots = " /Annots [" + " ".join(f"{self.add(a)} 0 R" for a in annotations) + "]"
        number = self.add(f"<< /Type /Page /Parent {self.pages_id} 0 R /MediaBox [0 0 612 792] /Contents {stream} 0 R "
                          f"/Resources << /Font << /F1 {self.font} 0 R >> /XObject << /Im1 {self.image} 0 R >> >>"
                          f"{annots} >>")
        self.pages.append(number)
        return number

    def build(self) -> bytes:
        kids = " ".join(f"{n} 0 R" for n in self.pages)
        self.objects[self.pages_id - 1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(self.pages)} >>".encode()
        catalog = self.add(f"<< /Type /Catalog /Pages {self.pages_id} 0 R {self.catalog_extra} >>")
        info = self.add(f"<< {self.info} >>") if self.info else None
        out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for number, body in enumerate(self.objects, start=1):
            offsets.append(len(out))
            out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
        xref = len(out)
        out += f"xref\n0 {len(self.objects) + 1}\n0000000000 65535 f \n".encode()
        out += b"".join(f"{offset:010d} 00000 n \n".encode() for offset in offsets)
        trailer = f"/Size {len(self.objects) + 1} /Root {catalog} 0 R" + (f" /Info {info} 0 R" if info else "")
        trailer += self.trailer_extra
        out += f"trailer\n<< {trailer} >>\nstartxref\n{xref}\n%%EOF\n".encode()
        return bytes(out)


PDF_PAGE_1 = ["Rheumatology follow-up", "", "Patient: Maria Gonzalez  MRN: 4482913",
              "DOB: 03/14/1961  Phone: (419) 555-0182", "", "Assessment: seropositive RA; methotrexate 15 mg weekly."]
PDF_PAGE_2 = ["Plan: recheck CBC and LFTs in 8 weeks.", "", "Email: maria.gonzalez@example.org"]
PDF_GOLD = [
    _gold("Maria Gonzalez", "PATIENT", "body"), _gold("4482913", "MRN", "body"),
    _gold("03/14/1961", "DATE", "body"), _gold("(419) 555-0182", "PHONE", "body"),
    _gold("maria.gonzalez@example.org", "EMAIL", "body"),
    _gold("5519027", "MRN", "form_field"),
    _gold("(419) 555-0147", "PHONE", "annotation", True),
    _gold("Dana Whitfield", "PERSON", "annotation", True),
    _gold("https://portal.example.org/patients/4482913", "URL", "link", True),
    _gold("4482913", "MRN", "properties", True),
    _gold("Alan Reyes", "PERSON", "properties", True),
    _gold("(419) 555-0111", "PHONE", "bookmark", True),
    _gold("m.gonzalez@example.org", "EMAIL", "xmp", True),
]
_XMP = ('<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description><rdf:Alt><rdf:li xml:lang="x-default">'
        "Email: m.gonzalez@example.org</rdf:li></rdf:Alt></dc:description></rdf:Description></rdf:RDF>"
        '</x:xmpmeta><?xpacket end="w"?>')


def pdf_builder() -> PdfBuilder:
    """Two text pages with a note, a link, a filled form field, properties, a bookmark and XMP metadata."""
    pdf = PdfBuilder()
    field = ("<< /Type /Annot /Subtype /Widget /FT /Tx /T (prior_mrn) /TU (Prior chart number) "
             "/V (Prior MRN: 5519027) /Rect [72 560 300 580] >>")
    first = pdf.page(text_stream(PDF_PAGE_1), [
        "<< /Type /Annot /Subtype /Text /Rect [400 700 420 720] /T (Dana Whitfield) /M (D:20260203091400Z) "
        f"/Contents {_pdf_string('Daughter can be reached at Phone: (419) 555-0147')} >>",
        "<< /Type /Annot /Subtype /Link /Rect [72 600 300 615] "
        "/A << /S /URI /URI (https://portal.example.org/patients/4482913) >> >>",
        field,
    ])
    pdf.page(text_stream(PDF_PAGE_2) + " " + LOGO_STREAM)
    field_id = pdf.objects.index(field.encode("latin-1")) + 1
    bookmark = pdf.add(f"<< /Title {_pdf_string('Pharmacy Phone: (419) 555-0111')} /Parent {len(pdf.objects) + 2} 0 R "
                       f"/Dest [{first} 0 R /Fit] >>")
    outlines = pdf.add(f"<< /Type /Outlines /First {bookmark} 0 R /Last {bookmark} 0 R /Count 1 >>")
    metadata = pdf.stream("/Type /Metadata /Subtype /XML", _XMP)
    pdf.catalog_extra = (f"/Outlines {outlines} 0 R /Metadata {metadata} 0 R "
                         f"/AcroForm << /Fields [{field_id} 0 R] >>")
    pdf.info = ("/Title (Follow-up for MRN: 4482913) /Author (Alan Reyes) /Producer (Synthetic) "
                "/CreationDate (D:20260203090000Z)")
    return pdf


def pdf_note() -> Fixture:
    return Fixture("note.pdf", pdf_builder().build(), list(PDF_GOLD))


def pdf_scanned() -> Fixture:
    """Page 1 has text; page 2 is a picture of a page with no text: release must be blocked."""
    pdf = PdfBuilder()
    pdf.page(text_stream(PDF_PAGE_1))
    pdf.page(SCAN_STREAM)
    return Fixture("note_scanned.pdf", pdf.build(), list(PDF_GOLD[:4]))


def pdf_scan_with_text_layer() -> Fixture:
    """A scanned page that carries an invisible text layer from character recognition."""
    pdf = PdfBuilder()
    pdf.page(SCAN_STREAM + " " + text_stream(PDF_PAGE_1, invisible=True))
    return Fixture("note_scan_text_layer.pdf", pdf.build(), list(PDF_GOLD[:4]))


def pdf_outlined_text() -> Fixture:
    """Text drawn as shapes: something is on the page, but there is no text to read."""
    pdf = PdfBuilder()
    pdf.page(OUTLINE_STREAM)
    return Fixture("note_outlined.pdf", pdf.build(), [])


ALL = (txt_note, txt_cp1252, csv_table, docx_note, docx_with_embedded_object, pdf_note, pdf_scanned,
       pdf_scan_with_text_layer, pdf_outlined_text)


def main() -> None:
    parser = argparse.ArgumentParser(description="Write the synthetic fixtures and gold.json to a folder.")
    parser.add_argument("--out", required=True, type=Path)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    gold = {}
    for make in ALL:
        fixture = make()
        (out / fixture.name).write_bytes(fixture.data)
        gold[fixture.name] = fixture.gold
    (out / "gold.json").write_text(json.dumps(gold, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {len(gold)} files and gold.json to {out}")


if __name__ == "__main__":
    main()
