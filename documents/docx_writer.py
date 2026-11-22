"""Word download (contract 0.4.0, decision D-33): a new .docx built from the redacted units only.

The package holds the visible text of the source in its order: body paragraphs and tables, then
footnotes, endnotes and the text read from pictures, with the source's headers and footers in one
header and one footer. Nothing else from the source goes in: no styles, comments, tracked changes,
properties, fields, links, pictures or embedded files, so nothing hidden can travel with it. The
original text of a unit is never read here.
"""

from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

from contracts import CanonicalDocument, ContentUnit, DocumentResult

from .export import _blocks

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_FIXED = (1980, 1, 1, 0, 0, 0)


def _part(unit: ContentUnit) -> str:
    part = (unit.locator.part or "") if unit.locator.kind == "docx_part" else ""
    if part.startswith("header"):
        return "header"
    if part.startswith("footer"):
        return "footer"
    return "body"


def _run(text: str) -> str:
    pieces = []
    for i, line in enumerate(_NOT_XML.sub(" ", text).split("\n")):
        if i:
            pieces.append("<w:br/>")
        for j, piece in enumerate(line.split("\t")):
            if j:
                pieces.append("<w:tab/>")
            if piece:
                pieces.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
    return f"<w:r>{''.join(pieces)}</w:r>" if pieces else ""


def _paragraph(text: str) -> str:
    return f"<w:p>{_run(text)}</w:p>"


def _table(rows: list[list[str]]) -> str:
    width = max((len(row) for row in rows), default=1) or 1
    border = '<w:{0} w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
    borders = "".join(border.format(side) for side in ("top", "left", "bottom", "right", "insideH", "insideV"))
    grid = "".join('<w:gridCol w:w="%d"/>' % (9360 // width) for _ in range(width))
    body = []
    for row in rows:
        cells = "".join(f'<w:tc><w:tcPr><w:tcW w:w="{9360 // width}" w:type="dxa"/></w:tcPr>{_paragraph(cell)}</w:tc>'
                        for cell in row + [""] * (width - len(row)))
        body.append(f"<w:tr>{cells}</w:tr>")
    return (f'<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>{borders}</w:tblBorders></w:tblPr>'
            f"<w:tblGrid>{grid}</w:tblGrid>{''.join(body)}</w:tbl>")


def _content(blocks: list[tuple[str, object]]) -> str:
    out = []
    for kind, content in blocks:
        if kind == "table":
            out.append(_table(content))
            out.append("<w:p/>")               # Word needs a paragraph between two tables
        else:
            out.append(_paragraph(content))
    return "".join(out)


class DocxWriter:
    """A Word file with the redacted text of a Word upload."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "docx") -> bytes:
        parts = {name: _blocks(doc, result, lambda u, n=name: _part(u) == n) for name in ("header", "body", "footer")}
        refs, rels, overrides = [], [], []
        for name in ("header", "footer"):
            if parts[name]:
                refs.append(f'<w:{name}Reference w:type="default" r:id="rId{name}"/>')
                rels.append(f'<Relationship Id="rId{name}" Type="{_R}/{name}" Target="{name}1.xml"/>')
                overrides.append(f'<Override PartName="/word/{name}1.xml" ContentType="{_DOC}.{name}+xml"/>')
        section = ('<w:sectPr>' + "".join(refs) + '<w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" '
                   'w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
        body = _content(parts["body"]) or "<w:p/>"
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
            def put(name: str, text: str) -> None:
                package.writestr(zipfile.ZipInfo(name, _FIXED),
                                 '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)

            put("[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                '<Default Extension="xml" ContentType="application/xml"/>'
                f'<Override PartName="/word/document.xml" ContentType="{_DOC}.document.main+xml"/>'
                + "".join(overrides) + "</Types>")
            put("_rels/.rels", f'<Relationships xmlns="{_PKG}"><Relationship Id="rId1" Type="{_R}/officeDocument" '
                'Target="word/document.xml"/></Relationships>')
            put("word/_rels/document.xml.rels", f'<Relationships xmlns="{_PKG}">{"".join(rels)}</Relationships>')
            put("word/document.xml", f'<w:document xmlns:w="{_W}" xmlns:r="{_R}"><w:body>{body}{section}'
                                     "</w:body></w:document>")
            for name, tag in (("header", "hdr"), ("footer", "ftr")):
                if parts[name]:
                    put(f"word/{name}1.xml", f'<w:{tag} xmlns:w="{_W}" xmlns:r="{_R}">{_content(parts[name])}</w:{tag}>')
        return out.getvalue()


def read_back_docx(data: bytes) -> list[tuple[None, bytes]]:
    """All text of a written Word file, read as an upload is, for the download re-scan (R5.4)."""
    from .docx_adapter import DocxAdapter

    doc = DocxAdapter().read(data, "read-back")
    if doc.unsupported:
        raise ValueError("the written Word file could not be read back")
    return [(None, "\n\n".join(u.text for u in doc.units).encode("utf-8"))]
