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
import zlib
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


# -- XLSX (contract 0.4.0) ------------------------------------------------------------------------
_XL = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_XL_CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def _xl_cell(ref: str, value, style: int | None = None, formula: str | None = None) -> str:
    s = f' s="{style}"' if style is not None else ""
    f = f"<f>{escape(formula)}</f>" if formula else ""
    if isinstance(value, (int, float)):
        return f'<c r="{ref}"{s}>{f}<v>{value}</v></c>'
    if formula:
        return f'<c r="{ref}" t="str"{s}>{f}<v>{escape(value)}</v></c>'
    return f'<c r="{ref}" t="inlineStr"{s}><is><t xml:space="preserve">{escape(value)}</t></is></c>'


def _xl_sheet(rows: list[tuple[int, list[str], bool]], extra: str = "") -> str:
    body = "".join(f'<row r="{r}"{" hidden=\"1\"" if hidden else ""}>{"".join(cells)}</row>' for r, cells, hidden in rows)
    return _XML + f'<worksheet xmlns="{_XL}"><sheetData>{body}</sheetData>{extra}</worksheet>'


def build_xlsx(sheets: list[tuple[str, str, bool]], extra_parts: dict[str, str | bytes] | None = None,
               shared: list[str] | None = None) -> bytes:
    """An .xlsx package: sheets are (name, worksheet XML, hidden). Style 1 shows a date."""
    rels = "".join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   f'relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in range(1, len(sheets) + 1))
    book = "".join(f'<sheet name={quoteattr(name)} sheetId="{i}" r:id="rId{i}"{" state=\"hidden\"" if hidden else ""}/>'
                   for i, (name, _, hidden) in enumerate(sheets, 1))
    parts: dict[str, str | bytes] = {
        "[Content_Types].xml": (
            _XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/xl/workbook.xml" ContentType="{_XL_CT}.sheet.main+xml"/></Types>'),
        "_rels/.rels": (
            _XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'officeDocument" Target="xl/workbook.xml"/></Relationships>'),
        "xl/workbook.xml": (_XML + f'<workbook xmlns="{_XL}" xmlns:r="{R}"><sheets>{book}</sheets>'
                            '<definedNames><definedName name="Lead_Contact">Sheet1!$B$2</definedName></definedNames>'
                            '</workbook>'),
        "xl/_rels/workbook.xml.rels": (
            _XML + f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{rels}'
            '<Relationship Id="rId90" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            'sharedStrings" Target="sharedStrings.xml"/></Relationships>'),
        "xl/styles.xml": (_XML + f'<styleSheet xmlns="{_XL}"><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="14"/>'
                          '</cellXfs></styleSheet>'),
        "xl/sharedStrings.xml": (_XML + f'<sst xmlns="{_XL}">' + "".join(
            f'<si><t xml:space="preserve">{escape(v)}</t></si>' for v in (shared or [])) + "</sst>"),
    }
    for i, (_, xml, _) in enumerate(sheets, 1):
        parts[f"xl/worksheets/sheet{i}.xml"] = xml
    parts.update(extra_parts or {})
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        for name, content in parts.items():
            package.writestr(name, content)
    return out.getvalue()


def xlsx_parts() -> tuple[list[tuple[str, str, bool]], dict[str, str], list[str]]:
    shared = ["Maria Gonzalez"]
    visible = _xl_sheet([
        (1, [_xl_cell("A1", "MRN"), _xl_cell("B1", "Name"), _xl_cell("C1", "DOB"), _xl_cell("D1", "Phone"),
             _xl_cell("E1", "Diagnosis"), _xl_cell("F1", "Notes")], False),
        (2, [_xl_cell("A2", 4482913), '<c r="B2" t="s"><v>0</v></c>', _xl_cell("C2", 22354, style=1),
             _xl_cell("D2", "(419) 555-0182"), _xl_cell("E2", "Rheumatoid arthritis"),
             _xl_cell("F2", "Daughter can be reached at Phone: (419) 555-0147")], False),
        (3, [_xl_cell("A3", 5519027), _xl_cell("B3", "Owen Bradley"), _xl_cell("C3", "11/02/1948"),
             _xl_cell("D3", "(567) 555-0143"), _xl_cell("E3", "Gout"),
             _xl_cell("F3", "Email: owen.bradley@example.org", formula='"Email: owen.bradley@example.org"')], False),
        (4, [_xl_cell("A4", 6603318), _xl_cell("B4", "Hidden Row Person"), _xl_cell("D4", "(567) 555-0199")], True),
    ], extra='<headerFooter><oddHeader>&amp;LPatient: Maria Gonzalez</oddHeader></headerFooter>')
    hidden = _xl_sheet([(1, [_xl_cell("A1", "Backup contact: Phone: (419) 555-0123")], False)])
    sheets = [("Gonzalez follow-up", visible, False), ("Old", hidden, True)]
    extra = {
        "xl/comments1.xml": (_XML + f'<comments xmlns="{_XL}"><authors><author>Dana Whitfield</author></authors>'
                             '<commentList><comment ref="B2" authorId="0"><text><r><t>Pharmacy Phone: (419) 555-0111'
                             '</t></r></text></comment></commentList></comments>'),
        "docProps/core.xml": (
            _XML + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
            'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Alan Reyes</dc:creator>'
            '</cp:coreProperties>'),
    }
    return sheets, extra, shared


# A workbook with every kind of hidden content (D-38). Cells in hidden rows and sheets are read like
# any other cell (D-32), so they are visible units and are in the download, replaced.
XLSX_WORKBOOK_GOLD = [
    _gold("4482913", "MRN", "column"), _gold("Maria Gonzalez", "PATIENT", "column"),
    _gold("1961-03-14", "DATE", "date_cell"), _gold("(419) 555-0182", "PHONE", "column"),
    _gold("(419) 555-0147", "PHONE", "free_text"), _gold("5519027", "MRN", "column"),
    _gold("Owen Bradley", "PATIENT", "column"), _gold("11/02/1948", "DATE", "column"),
    _gold("(567) 555-0143", "PHONE", "column"), _gold("owen.bradley@example.org", "EMAIL", "free_text"),
    _gold("Hidden Row Person", "PATIENT", "hidden_row"), _gold("(567) 555-0199", "PHONE", "hidden_row"),
    _gold("(419) 555-0123", "PHONE", "hidden_sheet"), _gold("Gonzalez follow-up", "PATIENT", "sheet_name", True),
    _gold("(419) 555-0111", "PHONE", "comment", True), _gold("Dana Whitfield", "PERSON", "comment", True),
    _gold("Alan Reyes", "PERSON", "properties", True), _gold("Maria Gonzalez", "PATIENT", "header_footer", True),
]


def xlsx_workbook() -> Fixture:
    sheets, extra, shared = xlsx_parts()
    return Fixture("patients.xlsx", build_xlsx(sheets, extra, shared), list(XLSX_WORKBOOK_GOLD))


def xlsx_with_macros() -> Fixture:
    """A workbook with a macro project: release must be blocked."""
    sheets, extra, shared = xlsx_parts()
    extra["xl/vbaProject.bin"] = b"\xd0\xcf\x11\xe0 synthetic macro project"
    return Fixture("patients_macros.xlsx", build_xlsx(sheets, extra, shared), list(XLSX_WORKBOOK_GOLD))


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

    def picture(self, picture) -> int:
        """A real picture (a PIL image) as an image object, for pictures with text in them."""
        gray = picture.convert("L")
        return self.stream(f"/Type /XObject /Subtype /Image /Width {gray.width} /Height {gray.height} "
                           "/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode",
                           zlib.compress(gray.tobytes()))

    def page(self, content: str, annotations: list[str] | None = None, image: int | None = None) -> int:
        stream = self.stream("", content)
        annots = ""
        if annotations:
            annots = " /Annots [" + " ".join(f"{self.add(a)} 0 R" for a in annotations) + "]"
        number = self.add(f"<< /Type /Page /Parent {self.pages_id} 0 R /MediaBox [0 0 612 792] /Contents {stream} 0 R "
                          f"/Resources << /Font << /F1 {self.font} 0 R >> /XObject << /Im1 {image or self.image} 0 R >> >>"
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


def scan_of(lines: list[str], top: int = 720):
    """A 300 dpi picture of a letter page with `lines` where text_stream() puts them, so an
    invisible text layer lies over the same words, as after character recognition."""
    from PIL import Image, ImageDraw, ImageFont

    from pdfminer.fontmetrics import FONT_METRICS

    widths = FONT_METRICS["Helvetica"][1]
    dpi = 300 / 72
    font = ImageFont.load_default(size=int(11 * dpi))
    picture = Image.new("L", (int(612 * dpi), int(792 * dpi)), 255)
    draw = ImageDraw.Draw(picture)
    for i, line in enumerate(lines):
        x = 72.0
        for ch in line:                       # each letter where Helvetica puts it, as an OCR layer would
            draw.text((x * dpi, (792 - top + 18 * i) * dpi), ch, fill=0, font=font, anchor="ls")
            x += widths.get(ch, 556) * 11 / 1000
    return picture


def pdf_scan_with_text_layer() -> Fixture:
    """A scanned page that carries an invisible text layer from character recognition."""
    pdf = PdfBuilder()
    scan = pdf.picture(scan_of(PDF_PAGE_1))
    pdf.page(SCAN_STREAM + " " + text_stream(PDF_PAGE_1, invisible=True), image=scan)
    return Fixture("note_scan_text_layer.pdf", pdf.build(), list(PDF_GOLD[:4]))


def pdf_outlined_text() -> Fixture:
    """Text drawn as shapes: something is on the page, but there is no text to read."""
    pdf = PdfBuilder()
    pdf.page(OUTLINE_STREAM)
    return Fixture("note_outlined.pdf", pdf.build(), [])


# -- Pictures with text in them (OCR, contract 0.3.0) ----------------------------------------------
def text_picture(lines: list[str], width: int = 1700, size: int = 44, height: int | None = None):
    """Black text on white, drawn with Pillow's own font, so every system draws it the same way."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=size)
    step = int(size * 1.6)
    picture = Image.new("L", (width, height or step * len(lines) + 2 * size), 255)
    draw = ImageDraw.Draw(picture)
    for i, line in enumerate(lines):
        draw.text((size, size + i * step), line, fill=0, font=font)
    return picture


SCAN_LINES = ["Referral note", "Patient: Harriet Vance  MRN: 7730215", "Phone: (614) 555-0193",
              "Plan: physical therapy twice weekly."]
SCAN_GOLD = [_gold("Harriet Vance", "PATIENT", "scan"), _gold("7730215", "MRN", "scan"),
             _gold("(614) 555-0193", "PHONE", "scan")]


def pdf_scan() -> Fixture:
    """Page 1 has a text layer; page 2 is a scanned page (one picture of text, no text layer)."""
    pdf = PdfBuilder()
    pdf.page(text_stream(PDF_PAGE_1))
    scan = pdf.picture(text_picture(SCAN_LINES, width=2550, size=48, height=3300))
    pdf.page(SCAN_STREAM, image=scan)
    return Fixture("note_scan.pdf", pdf.build(), list(PDF_GOLD[:4]) + list(SCAN_GOLD))


LABEL_LINES = ["Referred by Ottoline Varga"]


def pdf_pasted_label() -> Fixture:
    """A typed note and a picture pasted on the page that shows a name the text layer does not have."""
    pdf = PdfBuilder()
    label = pdf.picture(text_picture(LABEL_LINES, width=1100, size=44))
    pdf.page(text_stream(["Visit summary for knee pain follow up.", "Continue physical therapy twice weekly."])
             + " q 330 0 0 50 72 560 cm /Im1 Do Q", image=label)
    return Fixture("note_label.pdf", pdf.build(), [_gold("Ottoline Varga", "PERSON", "picture")])


def png_scan() -> Fixture:
    buffer = io.BytesIO()
    text_picture(SCAN_LINES, width=1700, size=40).save(buffer, format="PNG")
    return Fixture("scan.png", buffer.getvalue(), list(SCAN_GOLD))


def jpg_photo_of_note() -> Fixture:
    """A JPEG with the author and date in its EXIF fields."""
    from PIL import Image

    picture = text_picture(SCAN_LINES, width=1700, size=40).convert("RGB")
    exif = Image.Exif()
    exif[0x013B] = "Dana Whitfield"                 # Artist
    exif[0x0132] = "2026:02:03 09:14:00"            # DateTime
    buffer = io.BytesIO()
    picture.save(buffer, format="JPEG", quality=92, exif=exif)
    return Fixture("scan.jpg", buffer.getvalue(), list(SCAN_GOLD) + [_gold("Dana Whitfield", "PERSON", "exif", True)])


XLSX_ROWS = [["Patient name", "MRN", "DOB", "Visit reason", "Charges"],
             ["Maria Gonzalez", "4482913", 22354, "Follow-up for RA", 120.5],
             ["Harriet Vance", "7730215", 19410, "Knee pain", 85]]
XLSX_GOLD = [_gold("Maria Gonzalez", "PATIENT", "cell"), _gold("4482913", "MRN", "cell"),
             _gold("1961-03-14", "DATE", "cell"), _gold("Harriet Vance", "PATIENT", "cell"),
             _gold("7730215", "MRN", "cell"), _gold("1953-02-20", "DATE", "cell"),
             _gold("Alan Reyes", "PERSON", "properties", True), _gold("(419) 555-0147", "PHONE", "comment", True)]


def xlsx_table() -> Fixture:
    """A workbook with a date column (serial numbers in a date style), a comment and properties."""
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    rows = []
    for r, row in enumerate(XLSX_ROWS, start=1):
        cells = []
        for c, value in enumerate(row):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(value, str):
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>')
            else:
                style = ' s="1"' if c == 2 else ""
                cells.append(f'<c r="{ref}"{style}><v>{value}</v></c>')
        rows.append(f'<row r="{r}">{"".join(cells)}</row>')
    parts = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets><sheet name="Clinic list" sheetId="1" '
        'r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/worksheet" '
        f'Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{rel}/styles" Target="styles.xml"/>'
        '</Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{main}"><numFmts count="1"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/>'
        '</numFmts><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="164"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{main}"><sheetData>{"".join(rows)}</sheetData></worksheet>',
        "xl/worksheets/_rels/sheet1.xml.rels": f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" '
        f'Type="{rel}/comments" Target="../comments1.xml"/></Relationships>',
        "xl/comments1.xml": f'<comments xmlns="{main}"><authors><author>Dana Whitfield</author></authors><commentList>'
        '<comment ref="A2" authorId="0"><text><r><t>Daughter can be reached at Phone: (419) 555-0147</t></r></text>'
        '</comment></commentList></comments>',
        "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
        'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Alan Reyes</dc:creator>'
        '</cp:coreProperties>',
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        for name, text in parts.items():
            package.writestr(name, _XML + text)
    return Fixture("clinic_list.xlsx", buffer.getvalue(), list(XLSX_GOLD))


def json_record() -> Fixture:
    record = {"patient": {"name": "Maria Gonzalez", "mrn": "4482913", "phone": "(419) 555-0182"},
              "visits": [{"date": "03/14/2026", "reason": "Follow-up for RA"}], "active": True}
    gold = [_gold("Maria Gonzalez", "PATIENT", "value"), _gold("4482913", "MRN", "value"),
            _gold("(419) 555-0182", "PHONE", "value"), _gold("03/14/2026", "DATE", "value")]
    return Fixture("record.json", json.dumps(record, indent=2).encode(), gold)


def md_note() -> Fixture:
    text = "# Follow-up\n\n" + TXT_NOTE.replace("Patient:", "- Patient:")
    return Fixture("note.md", text.encode(), [g for g in TXT_GOLD])


# -- Faces and codes in pictures (contract 0.9.0, D-47) ---------------------------------------------
def drawn_face(size: int = 250):
    """A face drawn with shapes (no photo of anyone), which the face detector finds."""
    from PIL import Image, ImageDraw, ImageFilter

    picture = Image.new("L", (size * 2, size * 2), 235)
    draw = ImageDraw.Draw(picture)
    cx, cy, s = size, size, size / 2
    draw.ellipse((cx - s * 0.75, cy - s, cx + s * 0.75, cy + s * 1.05), fill=175)
    draw.ellipse((cx - s * 0.85, cy - s * 1.25, cx + s * 0.85, cy - s * 0.45), fill=60)
    for ex in (-0.33, 0.33):
        draw.rectangle((cx + ex * s - s * 0.2, cy - s * 0.38, cx + ex * s + s * 0.2, cy - s * 0.3), fill=70)
        draw.ellipse((cx + ex * s - s * 0.15, cy - s * 0.22, cx + ex * s + s * 0.15, cy - s * 0.08), fill=40)
    draw.polygon([(cx, cy - s * 0.05), (cx - s * 0.1, cy + s * 0.3), (cx + s * 0.1, cy + s * 0.3)], fill=140)
    draw.ellipse((cx - s * 0.3, cy + s * 0.45, cx + s * 0.3, cy + s * 0.6), fill=90)
    return picture.filter(ImageFilter.GaussianBlur(size / 60))


_EAN_L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
_EAN_G = ["0100111", "0110011", "0011011", "0100001", "0011101", "0111001", "0000101", "0010001", "0001001", "0010111"]
_EAN_R = ["1110010", "1100110", "1101100", "1000010", "1011100", "1001110", "1010000", "1000100", "1001000", "1110100"]
_EAN_FIRST = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]


def barcode_picture(code: str = "4006381333931", module: int = 4, height: int = 300, pad: int = 300):
    """An EAN-13 barcode drawn bar by bar (synthetic number), with its quiet zone."""
    from PIL import Image, ImageDraw

    d = [int(c) for c in code]
    bits = ("101" + "".join((_EAN_L if p == "L" else _EAN_G)[x] for p, x in zip(_EAN_FIRST[d[0]], d[1:7]))
            + "01010" + "".join(_EAN_R[x] for x in d[7:]) + "101")
    picture = Image.new("L", (len(bits) * module + 2 * pad, height + 2 * pad), 255)
    draw = ImageDraw.Draw(picture)
    for i, bit in enumerate(bits):
        if bit == "1":
            draw.rectangle((pad + i * module, pad, pad + (i + 1) * module - 1, pad + height), fill=0)
    return picture


def qr_picture(text: str = "MRN: 4482913", scale: int = 8, pad: int = 120):
    """A QR code of synthetic text, drawn with OpenCV's encoder."""
    import cv2
    from PIL import Image

    matrix = cv2.QRCodeEncoder.create().encode(text)
    code = Image.fromarray(matrix).resize((matrix.shape[1] * scale, matrix.shape[0] * scale), Image.NEAREST)
    picture = Image.new("L", (code.width + 2 * pad, code.height + 2 * pad), 255)
    picture.paste(code, (pad, pad))
    return picture


def docx_with_picture() -> Fixture:
    """A Word file with a picture of a referral note in it (word/media)."""
    buffer = io.BytesIO()
    text_picture(SCAN_LINES, width=1700, size=40).save(buffer, format="PNG")
    data = minimal_docx("Clinic letter. The referral is in the picture below.", **{"word/media/image1.png": buffer.getvalue()})
    return Fixture("letter_picture.docx", data, list(SCAN_GOLD))


ALL = (txt_note, txt_cp1252, csv_table, docx_note, docx_with_embedded_object, pdf_note, pdf_scanned,
       pdf_scan_with_text_layer, pdf_outlined_text, pdf_scan, pdf_pasted_label, png_scan, jpg_photo_of_note,
       xlsx_table, xlsx_workbook, xlsx_with_macros, json_record, md_note, docx_with_picture)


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
