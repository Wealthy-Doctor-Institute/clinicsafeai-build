"""Word download that keeps the source's formatting (contract 0.7.0, decision D-45).

The download is a new package. Its layout is read from the uploaded file through allow-lists and
written again element by element; its text is the redacted text of each unit
(`DocumentResult.redacted_units`), written into the runs the original text had:

- kept: page size, margins, columns and section breaks; paragraph styles, alignment, indents,
  spacing, borders, shading, tab stops and list numbering; character formatting (font, size,
  bold, italic, underline, colour, highlight, superscript); tables with their grid widths,
  borders, shading, merged cells and header rows; headers and footers, with live page numbers;
  footnotes and endnotes; text in text boxes (as paragraphs after their anchor); style
  definitions (a custom style is renamed "Custom style N"); list definitions (a list label with
  letters in it is replaced by a plain number or bullet); theme fonts written out by name.
- left out: comments, tracked deletions, revision marks and dates, properties, people, field
  codes other than page numbers, hyperlink targets, bookmarks, content-control settings,
  pictures, charts and embedded objects (D-33), hidden-text formatting, alternate text, custom
  XML, web settings, glossary documents and every part not named above.

Each character of a unit's redacted text takes the formatting of the source character it stands
for (`documents/_styled.py`); a code takes the formatting of the first character of what it
replaces. The layout walk reads the source's run lengths and formatting, never its text into the
output. If the layout cannot be rebuilt, `ExportWriter` falls back to the plain Word writer.

The allow-lists below name elements. What their attributes may hold is in `documents/_values.py`: a value is a
free string in the XML of any file, so it is written only when Word can mean it, and lists and notes are counted anew.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from contracts import CanonicalDocument, DocumentResult

from ._names import builtin_style_name, known_font
from ._styled import owners
from ._symbols import shown, symbol
from ._values import WORD, kept
from .docx_adapter import MAX_PART_BYTES, _local, _parse, _Reader, _Story, run_font
from .inventory import Inventory, classify_docx_part

_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_DOC = "application/vnd.openxmlformats-officedocument.wordprocessingml"
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
_FIXED = (1980, 1, 1, 0, 0, 0)
_NS = f'xmlns:w="{_W}" xmlns:r="{_R}"'

# -- allow-lists: element -> allowed children (None: attributes only); their attributes: _values.WORD ----
_BORDER = {k: None for k in ("top", "left", "bottom", "right", "start", "end", "insideH", "insideV", "tl2br",
                             "tr2bl", "between", "bar")}
_MARGINS = {k: None for k in ("top", "left", "bottom", "right", "start", "end")}
RPR: dict = {k: None for k in (
    "rStyle", "rFonts", "b", "bCs", "i", "iCs", "caps", "smallCaps", "strike", "dstrike", "outline", "shadow",
    "emboss", "imprint", "noProof", "snapToGrid", "color", "spacing", "w", "kern", "position", "sz", "szCs",
    "highlight", "u", "effect", "bdr", "shd", "vertAlign", "rtl", "cs", "em", "lang")}
SECTPR: dict = {
    "footnotePr": {"pos": None, "numFmt": None, "numStart": None, "numRestart": None},
    "endnotePr": {"pos": None, "numFmt": None, "numStart": None, "numRestart": None},
    "type": None, "pgSz": None, "pgMar": None, "pgBorders": _BORDER, "lnNumType": None, "pgNumType": None,
    "cols": {"col": None}, "vAlign": None, "noEndnote": None, "titlePg": None, "textDirection": None, "bidi": None,
    "rtlGutter": None, "docGrid": None}
PPR: dict = {k: None for k in (
    "pStyle", "keepNext", "keepLines", "pageBreakBefore", "widowControl", "suppressLineNumbers", "shd",
    "suppressAutoHyphens", "spacing", "ind", "contextualSpacing", "mirrorIndents", "jc", "textDirection",
    "textAlignment", "outlineLvl", "bidi", "adjustRightInd", "snapToGrid", "kinsoku", "wordWrap",
    "overflowPunct", "topLinePunct", "autoSpaceDE", "autoSpaceDN")}
PPR.update({"numPr": {"ilvl": None, "numId": None}, "pBdr": _BORDER, "tabs": {"tab": None}, "rPr": RPR})
TBLPR: dict = {k: None for k in (
    "tblStyle", "tblpPr", "tblOverlap", "bidiVisual", "tblStyleRowBandSize", "tblStyleColBandSize", "tblW", "jc",
    "tblCellSpacing", "tblInd", "shd", "tblLayout", "tblLook")}
TBLPR.update({"tblBorders": _BORDER, "tblCellMar": _MARGINS})
TRPR: dict = {k: None for k in ("cnfStyle", "gridBefore", "gridAfter", "wBefore", "wAfter", "cantSplit", "trHeight",
                                "tblHeader", "tblCellSpacing", "jc")}
TCPR: dict = {k: None for k in ("cnfStyle", "tcW", "gridSpan", "hMerge", "vMerge", "shd", "noWrap", "textDirection",
                                "tcFitText", "vAlign", "hideMark")}
TCPR.update({"tcBorders": _BORDER, "tcMar": _MARGINS})
STYLE: dict = {k: None for k in ("name", "basedOn", "next", "link", "autoRedefine", "hidden", "uiPriority",
                                 "semiHidden", "unhideWhenUsed", "qFormat", "locked")}
STYLE.update({"pPr": PPR, "rPr": RPR, "tblPr": TBLPR, "trPr": TRPR, "tcPr": TCPR,
              "tblStylePr": {"pPr": PPR, "rPr": RPR, "tblPr": TBLPR, "trPr": TRPR, "tcPr": TCPR}})
LEVEL: dict = {k: None for k in ("start", "numFmt", "lvlRestart", "pStyle", "isLgl", "suff", "lvlText", "lvlJc")}
LEVEL.update({"pPr": PPR, "rPr": RPR})
_STYLE_REFS = {"pStyle", "rStyle", "tblStyle", "basedOn", "next", "link", "styleLink", "numStyleLink"}
_SEPARATORS = ("separator", "continuationSeparator", "continuationNotice")
_PAGE_FIELDS = {"PAGE", "NUMPAGES", "SECTIONPAGES"}
# A list label: places for numbers and signs, or one bullet; a sign font has a letter for each (U+F000 to U+F0FF).
_LIST_LABEL = re.compile(r"(?:%[1-9]|[\s.,:;()\[\]/\\\-–—·•▪◦○●■□◆◇➢➤✓✔*>+=~])*|\s*[o\uf000-\uf0ff]\s*")
_THEME_FONT = re.compile(r"^(minor|major)")


class LayoutError(Exception):
    """The source's layout could not be rebuilt; the caller uses the plain writer."""


def _w(name: str) -> str:
    return f"{{{_W}}}{name}"


def _given(element: ET.Element) -> list[tuple[str, str]]:
    """The attributes of an element in Word's own namespace, by their local names."""
    return [(_local(key), value) for key, value in element.attrib.items() if key.startswith(f"{{{_W}}}")]


def _written(attributes: list[tuple[str, str]]) -> str:
    return "".join(f" w:{name}={quoteattr(value)}" for name, value in attributes)


@dataclass
class _Segment:
    text: str                       # characters as the adapter reads them (lengths only are used)
    style: int                      # index into _Package.rpr
    kind: str = "text"              # text | tab | br | page | column
    field: str | None = None        # a page-number field this text is the result of


@dataclass
class _Para:
    segments: list[_Segment] = field(default_factory=list)
    marks: list[tuple[int, str]] = field(default_factory=list)   # (position, XML) of references and separators
    boxes: list[ET.Element] = field(default_factory=list)
    field_state: str | None = None
    instr: str = ""
    field_stack: list[str | None] = field(default_factory=list)

    @property
    def length(self) -> int:
        return sum(len(s.text) for s in self.segments)


class _Capture(_Reader):
    """The adapter's own walk, noting where each paragraph is, so units match paragraphs exactly."""

    def __init__(self, inv: Inventory) -> None:
        super().__init__(inv)
        self.where: dict[int, tuple[str, int]] = {}

    def paragraph(self, element, story, cell) -> None:
        self.where[id(element)] = (story.part, story.paragraphs)
        super().paragraph(element, story, cell)


class _Package:
    def __init__(self, source: bytes, doc: CanonicalDocument, result: DocumentResult) -> None:
        self.zip = zipfile.ZipFile(io.BytesIO(source))
        self.names = {i.filename.lower(): i for i in self.zip.infolist() if not i.is_dir()}
        if "word/document.xml" not in self.names:
            raise LayoutError("no document part")
        self.units = {(u.locator.part, u.locator.paragraph): u for u in doc.units
                      if not u.hidden and u.locator.kind == "docx_part"}
        self.shared = result.redacted_units
        self.findings: dict[str, list] = {}
        for f in result.findings:
            self.findings.setdefault(f.unit_id, []).append(f)
        self.rpr: list[str] = [""]
        self._rpr_index: dict[str, int] = {"": 0}
        self.style_ids: dict[str, str] = {}
        self.list_ids: dict[str, str] = {}              # the source's number of a list -> its number in the download
        self.note_ids: dict[str, dict[str, int]] = {}   # "footnote" or "endnote" -> the same for its notes
        self.theme_fonts: dict[str, str] = {}
        self.used_units: set[str] = set()

    def root(self, lower: str) -> ET.Element | None:
        info = self.names.get(lower)
        if info is None:
            return None
        with self.zip.open(info) as stream:
            raw = stream.read(MAX_PART_BYTES + 1)
        if len(raw) > MAX_PART_BYTES:
            raise LayoutError("part too large")
        try:
            return _parse(raw)
        except Exception as exc:                       # noqa: BLE001 - any parse problem: plain writer
            raise LayoutError("part unreadable") from exc

    # -- allow-listed copy ------------------------------------------------------------------------
    def copy(self, element: ET.Element, spec: dict | None, name: str | None = None) -> str:
        """An element with the attributes and children it may have; "" when it says nothing without a value that
        was left out."""
        tag = name or _local(element.tag)
        attrs = kept(WORD, tag, [(key, self._renamed(tag, value)) for key, value in _given(element)])
        if attrs is None:
            return ""
        if tag == "rFonts":
            attrs += self._theme_fonts_by_name(element)
        inner = ""
        if spec:
            inner = "".join(self.copy(child, spec[_local(child.tag)]) for child in element
                            if child.tag.startswith(f"{{{_W}}}") and _local(child.tag) in spec)
        if tag == "tabs" and not inner:
            return ""                                    # Word refuses a file with a list of no tab stops
        return f"<w:{tag}{_written(attrs)}>{inner}</w:{tag}>" if inner else f"<w:{tag}{_written(attrs)}/>"

    def _renamed(self, tag: str, value: str) -> str:
        """What refers to a style or a list, under its name in the download; a list nobody defines is no list (0)."""
        if tag in _STYLE_REFS:
            return self.style_ids.get(value, value)
        return self.list_ids.get(value, "0") if tag == "numId" else value

    def _theme_fonts_by_name(self, element: ET.Element) -> list[tuple[str, str]]:
        """Theme fonts written out by name, so no theme part is needed."""
        out = []
        for slot in ("ascii", "hAnsi", "eastAsia", "cs"):
            theme = element.get(_w(f"{slot}Theme"))
            if theme and element.get(_w(slot)) is None:
                match = _THEME_FONT.match(theme)
                font = self.theme_fonts.get(match.group(1)) if match else None
                if font:
                    out.append((slot, font))
        return out

    def style(self, rpr: ET.Element | None, own_font: bool = True) -> int:
        xml = self.copy(rpr, RPR, "rPr") if rpr is not None else ""
        if not own_font:
            xml = re.sub(r"<w:rFonts[^<>]*/>", "", xml)
        if xml in ("<w:rPr/>", "<w:rPr></w:rPr>"):
            xml = ""
        if xml not in self._rpr_index:
            self._rpr_index[xml] = len(self.rpr)
            self.rpr.append(xml)
        return self._rpr_index[xml]


def _branches(alternate: ET.Element) -> list[ET.Element]:
    choices = [c for c in alternate if _local(c.tag) == "Choice"]
    return choices[:1] or [c for c in alternate if _local(c.tag) == "Fallback"]


class _Builder:
    def __init__(self, pkg: _Package, where: dict[int, tuple[str, int]]) -> None:
        self.pkg = pkg
        self.where = where
        self.section = lambda props: ""             # set by write_docx_layout: a section break rebuilt

    # -- block level ------------------------------------------------------------------------------
    def blocks(self, element: ET.Element, in_cell: bool = False) -> str:
        out = []
        for child in element:
            name = _local(child.tag)
            if not child.tag.startswith(f"{{{_W}}}") and name not in ("AlternateContent", "Choice", "Fallback"):
                continue
            if name == "p":
                out.append(self.paragraph(child))
            elif name == "tbl":
                out.append(self.table(child))
            elif name == "AlternateContent":
                for branch in _branches(child):
                    out.append(self.blocks(branch, in_cell))
            elif name in ("sdt", "sdtContent", "customXml", "smartTag", "ins", "moveTo"):
                out.append(self.blocks(child, in_cell))
            elif name in ("sectPr",) or name.endswith("Pr"):
                continue                                  # body sectPr: written by the caller
            # bookmarks, comment ranges, permission marks, deleted blocks: left out
        text = "".join(out)
        if in_cell and not text.rstrip().endswith("</w:p>"):
            text += "<w:p/>"                              # a cell ends with a paragraph
        return text

    def table(self, element: ET.Element) -> str:
        out = ["<w:tbl>"]
        props = element.find(_w("tblPr"))
        out.append(self.pkg.copy(props, TBLPR) if props is not None else "<w:tblPr/>")
        grid = element.find(_w("tblGrid"))
        cols = [g for g in grid if _local(g.tag) == "gridCol"] if grid is not None else []
        out.append("<w:tblGrid>" + "".join(self.pkg.copy(g, None) for g in cols) + "</w:tblGrid>")
        for row in self._each(element, "tr"):
            out.append("<w:tr>")
            props = row.find(_w("trPr"))
            if props is not None:
                out.append(self.pkg.copy(props, TRPR))
            for cell in self._each(row, "tc"):
                out.append("<w:tc>")
                props = cell.find(_w("tcPr"))
                if props is not None:
                    out.append(self.pkg.copy(props, TCPR))
                out.append(self.blocks(cell, in_cell=True) or "<w:p/>")
                out.append("</w:tc>")
            out.append("</w:tr>")
        out.append("</w:tbl>")
        return "".join(out)

    @staticmethod
    def _each(element: ET.Element, target: str):
        """Rows of a table or cells of a row, through content controls and custom XML."""
        for child in element:
            name = _local(child.tag)
            if name == target:
                yield child
            elif name in ("sdt", "sdtContent", "customXml"):
                yield from _Builder._each(child, target)

    # -- paragraph -----------------------------------------------------------------------------------
    def paragraph(self, element: ET.Element) -> str:
        para = _Para()
        self.inline(element, para, None, False)
        props = element.find(_w("pPr"))
        ppr = self.pkg.copy(props, PPR) if props is not None else ""
        breaking = props.find(_w("sectPr")) if props is not None else None
        if breaking is not None:                        # a section break: its own page setup and headers
            sect = self.section(breaking)
            ppr = "<w:pPr>" + sect + "</w:pPr>" if ppr in ("", "<w:pPr/>") else ppr[:-len("</w:pPr>")] + sect + "</w:pPr>"
        body = self.runs(para, self.where.get(id(element)))
        out = f"<w:p>{ppr}{body}</w:p>"
        for box in para.boxes:                          # text boxes: their paragraphs after the anchor
            out += self.blocks(box)
        return out

    def inline(self, element: ET.Element, para: _Para, rpr: ET.Element | None, deleted: bool) -> None:
        pkg = self.pkg
        for child in element:
            name = _local(child.tag)
            if name == "r":
                self.inline(child, para, child.find(_w("rPr")), deleted)
            elif name == "t":
                if not deleted:
                    self._add(para, shown(child.text or "", run_font(element)), rpr, "text", shown_by_font=child.text)
            elif name == "sym":
                if not deleted:
                    self._add(para, symbol(child.get(_w("font")), child.get(_w("char"))), rpr, "text")
            elif name == "delText":
                continue
            elif name in ("instrText", "delInstrText"):
                if para.field_state == "instr" and not deleted:
                    para.instr += child.text or ""
            elif name == "fldChar":
                kind = child.get(_w("fldCharType"))
                if kind == "begin":
                    para.field_state, para.instr = "instr", ""
                elif kind == "separate":
                    para.field_state = "result"
                elif kind == "end":
                    para.field_state, para.instr = None, ""
            elif name in ("tab", "ptab"):
                if not deleted:
                    self._add(para, "\t", rpr, "tab")
            elif name in ("br", "cr"):
                if not deleted:
                    kind = child.get(_w("type"))
                    self._add(para, "\n", rpr, "page" if kind == "page" else "column" if kind == "column" else "br")
            elif name == "noBreakHyphen":
                if not deleted:
                    self._add(para, "-", rpr, "text")
            elif name in ("del", "moveFrom"):
                self.inline(child, para, rpr, True)
            elif name in ("ins", "moveTo"):
                self.inline(child, para, rpr, deleted)
            elif name == "txbxContent":
                para.boxes.append(child)
            elif name == "AlternateContent":
                for branch in _branches(child):
                    self.inline(branch, para, rpr, deleted)
            elif name in ("footnoteReference", "endnoteReference"):
                if not deleted:
                    ref = pkg.note_ids.get(name[:-len("Reference")], {}).get(child.get(_w("id")) or "")
                    if ref is not None:
                        para.marks.append((para.length, f"<w:r>{pkg.rpr[pkg.style(rpr)]}"
                                                         f"<w:{name} w:id=\"{ref}\"/></w:r>"))
            elif name in ("footnoteRef", "endnoteRef", "separator", "continuationSeparator"):
                para.marks.append((para.length, f"<w:r>{pkg.rpr[pkg.style(rpr)]}<w:{name}/></w:r>"))
            elif name == "fldSimple":
                code = (child.get(_w("instr")) or "").split()
                para.field_stack.append(code[0].upper() if code and code[0].upper() in _PAGE_FIELDS else None)
                self.inline(child, para, rpr, deleted)
                para.field_stack.pop()
            elif name in ("sdtPr", "docPr", "cNvPr") or name.endswith("Pr"):
                continue
            else:
                self.inline(child, para, rpr, deleted)

    def _add(self, para: _Para, text: str, rpr: ET.Element | None, kind: str, shown_by_font: str | None = None) -> None:
        live = None
        if para.field_state == "result":
            code = para.instr.split()
            live = code[0].upper() if code and code[0].upper() in _PAGE_FIELDS else None
        elif para.field_stack:
            live = para.field_stack[-1]
        own = shown_by_font in (None, "", text)              # else the sign itself is written, not its place in a picture font
        para.segments.append(_Segment(text, self.pkg.style(rpr, own), kind, live))

    def runs(self, para: _Para, where: tuple[str, int] | None) -> str:
        """The paragraph's runs: whitespace around the text as it was, and the unit's redacted text
        in the formatting of the characters it stands for."""
        style, kind, live = [], [], []
        for seg in para.segments:
            style += [seg.style] * len(seg.text)
            kind += [seg.kind] * len(seg.text)
            live += [seg.field] * len(seg.text)
        chars = "".join(s.text for s in para.segments)       # lengths and whitespace only
        lead = len(chars) - len(chars.lstrip())
        trail = len(chars) - len(chars.rstrip())
        unit = self.pkg.units.get(where) if where else None
        pieces: list[tuple[str, int, str, str | None, int]] = []   # (char, style, kind, field, source position)
        for i in range(lead):
            pieces.append((chars[i], style[i], kind[i], live[i], i))
        if unit is not None and unit.unit_id in self.pkg.shared:
            self.pkg.used_units.add(unit.unit_id)
            shared = self.pkg.shared[unit.unit_id]
            body_length = len(chars) - lead - trail
            own = owners(body_length, shared, self.pkg.findings.get(unit.unit_id, []))
            for ch, o in zip(shared, own):
                p = lead + o if body_length else max(lead - 1, 0)
                p = min(p, len(chars) - 1) if chars else 0
                if ch == "\t":
                    k = "tab"
                elif ch == "\n":
                    k = kind[p] if chars and kind[p] in ("page", "column") else "br"
                else:
                    k = "text"
                pieces.append((ch, style[p] if chars else 0, k, live[p] if chars else None, p))
        elif chars.strip():
            raise LayoutError("a paragraph with text has no unit")    # never write text the engine did not see
        for i in range(len(chars) - trail, len(chars)):
            if i >= lead:
                pieces.append((chars[i], style[i], kind[i], live[i], i))
        return self._emit(pieces, para.marks)

    def _emit(self, pieces, marks) -> str:
        out: list[str] = []
        marks = sorted(marks, key=lambda mark: mark[0])        # two in one place stay in their order
        m = 0
        run: list[str] = []
        current: tuple[int, str | None] | None = None

        def close() -> None:
            nonlocal run, current
            if current is not None and run:
                rpr = self.pkg.rpr[current[0]]
                xml = f"<w:r>{rpr}{''.join(run)}</w:r>"
                if current[1]:
                    xml = f'<w:fldSimple w:instr=" {current[1]} ">{xml}</w:fldSimple>'
                out.append(xml)
            run, current = [], None

        for ch, style, kind, live, position in pieces:
            while m < len(marks) and marks[m][0] <= position:
                close()
                out.append(marks[m][1])
                m += 1
            key = (style, live)
            if key != current:
                close()
                current = key
            if kind == "tab":
                run.append("<w:tab/>")
            elif kind in ("page", "column") and ch == "\n":
                run.append(f'<w:br w:type="{kind}"/>')
            elif ch == "\n":
                run.append("<w:br/>")
            else:
                text = _NOT_XML.sub(" ", ch)
                if run and run[-1].startswith('<w:t xml:space="preserve">'):
                    run[-1] = run[-1][:-6] + escape(text) + "</w:t>"
                else:
                    run.append(f'<w:t xml:space="preserve">{escape(text)}</w:t>')
        close()
        while m < len(marks):
            out.append(marks[m][1])
            m += 1
        return "".join(out)


def _plain_paragraph(text: str) -> str:
    pieces = []
    for i, line in enumerate(_NOT_XML.sub(" ", text).split("\n")):
        if i:
            pieces.append("<w:br/>")
        for j, piece in enumerate(line.split("\t")):
            if j:
                pieces.append("<w:tab/>")
            if piece:
                pieces.append(f'<w:t xml:space="preserve">{escape(piece)}</w:t>')
    return f"<w:p><w:r>{''.join(pieces)}</w:r></w:p>" if pieces else "<w:p/>"


def _style_ids(styles: ET.Element | None) -> dict[str, str]:
    """Styles that are not Word's own get neutral ids and names: their names and ids are free text. A
    style is Word's own when it is not marked custom and both its id and its name are made of words of
    Word's built-in style names (documents/_names.py); a template from another program may name a
    style for a person without marking it custom (SEC-11)."""
    out: dict[str, str] = {}
    if styles is None:
        return out
    n = 0
    for style in styles.iter(_w("style")):
        sid = style.get(_w("styleId"))
        if not sid:
            continue
        name = style.find(_w("name"))
        own = (style.get(_w("customStyle")) not in ("1", "true", "on") and builtin_style_name(sid)
               and builtin_style_name(name.get(_w("val")) if name is not None else sid))
        if not own:
            n += 1
            out[sid] = f"CustomStyle{n}"
    return out


def _abstract_ids(numbering: ET.Element | None) -> dict[str, str]:
    """List definitions, counted from 0 as Word counts them: a number of the source could be anybody's record number."""
    found = numbering.findall(_w("abstractNum")) if numbering is not None else []
    ids = dict.fromkeys(a.get(_w("abstractNumId")) or "" for a in found)
    return {source: str(n) for n, source in enumerate(i for i in ids if re.fullmatch(r"[0-9]{1,10}", i))}


def _list_ids(numbering: ET.Element | None) -> dict[str, str]:
    """Lists, counted from 1 as Word counts them (0 is "no list"); one without a definition is none."""
    if numbering is None:
        return {}
    abstract = _abstract_ids(numbering)
    ids = {}
    for num in numbering.findall(_w("num")):
        source, of = num.get(_w("numId")) or "", num.find(_w("abstractNumId"))
        if re.fullmatch(r"[0-9]{1,10}", source) and of is not None and of.get(_w("val")) in abstract:
            ids.setdefault(source, str(len(ids) + 1))
    return ids


def _note_ids(root: ET.Element | None, item: str) -> dict[str, int]:
    """Footnotes or endnotes, counted as Word counts them: the lines above the notes are -1 and 0, the notes 1, 2, ..."""
    found = root.findall(_w(item)) if root is not None else []
    notes = {n.get(_w("id")): n.get(_w("type")) in _SEPARATORS for n in found if re.fullmatch(r"-?[0-9]{1,10}", n.get(_w("id")) or "")}
    lines = 0
    for is_line in notes.values():
        if not is_line or lines == 2:
            break
        lines += 1
    return {source: n - lines for n, source in enumerate(notes, start=1)}


def _theme_fonts(theme: ET.Element | None) -> dict[str, str]:
    out: dict[str, str] = {}
    if theme is None:
        return out
    for slot, tag in (("major", "majorFont"), ("minor", "minorFont")):
        found = theme.find(f".//{{{_A}}}{tag}/{{{_A}}}latin")
        face = found.get("typeface") if found is not None else None
        if face and known_font(face):
            out[slot] = face
    return out


def _styles_xml(pkg: _Package, styles: ET.Element | None) -> str:
    out = [f"<w:styles {_NS}>"]
    if styles is not None:
        defaults = styles.find(_w("docDefaults"))
        if defaults is not None:
            out.append(pkg.copy(defaults, {"rPrDefault": {"rPr": RPR}, "pPrDefault": {"pPr": PPR}}))
        neutral = {sid: f"Custom style {n}" for n, sid in enumerate(pkg.style_ids, start=1)}
        for style in styles.findall(_w("style")):
            sid = style.get(_w("styleId"))
            if not sid:
                continue
            attrs = [(k, style.get(_w(k))) for k in ("type", "default", "customStyle") if style.get(_w(k)) is not None]
            attrs = kept(WORD, "style", attrs + [("styleId", pkg.style_ids.get(sid, sid))])
            name = style.find(_w("name"))                    # the one `_style_ids` looked at: a second one is left out
            inner = []
            for child in style:
                tag = _local(child.tag)
                if tag not in STYLE or not child.tag.startswith(f"{{{_W}}}"):
                    continue
                if child is name:
                    inner.append(f"<w:name w:val={quoteattr(neutral.get(sid, child.get(_w('val'), '')))}/>")
                elif tag != "name":
                    inner.append(pkg.copy(child, STYLE[tag]))
            out.append(f"<w:style{_written(attrs)}>{''.join(inner)}</w:style>")
    out.append("</w:styles>")
    return "".join(out)


def _numbering_xml(pkg: _Package, numbering: ET.Element | None) -> str | None:
    if numbering is None:
        return None
    out = [f"<w:numbering {_NS}>"]
    abstract_ids = _abstract_ids(numbering)
    for abstract in numbering.findall(_w("abstractNum")):
        aid = abstract_ids.get(abstract.get(_w("abstractNumId")) or "")
        if aid is None:
            continue
        inner = []
        for child in abstract:
            name = _local(child.tag)
            if name in ("multiLevelType", "styleLink", "numStyleLink"):
                inner.append(pkg.copy(child, None))
            elif name == "lvl":
                inner.append(_level(pkg, child))
        out.append(f'<w:abstractNum w:abstractNumId="{aid}">{"".join(inner)}</w:abstractNum>')
    for num in numbering.findall(_w("num")):
        nid, of = pkg.list_ids.get(num.get(_w("numId")) or ""), num.find(_w("abstractNumId"))
        aid = abstract_ids.get(of.get(_w("val")) or "") if of is not None else None
        if nid is None or aid is None:
            continue
        inner = [f'<w:abstractNumId w:val="{aid}"/>']
        for child in num.findall(_w("lvlOverride")):
            ilvl = child.get(_w("ilvl"), "0")
            if WORD["lvlOverride"]["ilvl"](ilvl):
                parts = [pkg.copy(c, None) if _local(c.tag) == "startOverride" else _level(pkg, c)
                         for c in child if _local(c.tag) in ("startOverride", "lvl")]
                inner.append(f'<w:lvlOverride w:ilvl="{ilvl}">{"".join(parts)}</w:lvlOverride>')
        out.append(f'<w:num w:numId="{nid}">{"".join(inner)}</w:num>')
    out.append("</w:numbering>")
    return "".join(out)


def _level(pkg: _Package, level: ET.Element) -> str:
    ilvl = level.get(_w("ilvl"), "0")
    if not WORD["lvl"]["ilvl"](ilvl):
        return ""                                            # no level of a list
    inner = []
    for child in level:
        name = _local(child.tag)
        if name not in LEVEL or not child.tag.startswith(f"{{{_W}}}"):
            continue
        if name == "lvlText":
            value = child.get(_w("val"), "")
            if not _LIST_LABEL.fullmatch(value):
                fmt = level.find(_w("numFmt"))
                value = "•" if fmt is not None and fmt.get(_w("val")) == "bullet" else f"%{int(ilvl) + 1}."
            inner.append(f"<w:lvlText w:val={quoteattr(value)}/>")
        else:
            inner.append(pkg.copy(child, LEVEL[name]))
    return f'<w:lvl w:ilvl="{ilvl}">{"".join(inner)}</w:lvl>'


def _settings_xml(settings: ET.Element | None) -> str:
    inner = []
    if settings is not None:
        for name in ("defaultTabStop", "evenAndOddHeaders"):
            found = settings.find(_w(name))
            attrs = kept(WORD, name, _given(found)) if found is not None else None
            if attrs or attrs is not None and name == "evenAndOddHeaders":       # the word alone means yes
                inner.append(f"<w:{name}{_written(attrs)}/>")
        items = []
        for item in settings.findall(f"{_w('compat')}/{_w('compatSetting')}"):
            attrs = kept(WORD, "compatSetting", _given(item))
            if attrs is not None and {name for name, value in attrs if value} == {"name", "uri", "val"}:
                items.append(f"<w:compatSetting{_written(attrs)}/>")
        if items:
            inner.append(f"<w:compat>{''.join(items)}</w:compat>")
    return f"<w:settings {_NS}>{''.join(inner)}</w:settings>"


def _rels(root: ET.Element | None) -> dict[str, str]:
    """Relationship id -> target part name (lower case, under word/)."""
    out: dict[str, str] = {}
    if root is None:
        return out
    for rel in root:
        rid, target, mode = rel.get("Id"), rel.get("Target") or "", rel.get("TargetMode")
        if rid and mode != "External":
            name = target.lstrip("/")
            out[rid] = (name if name.startswith("word/") else "word/" + name).lower()
    return out


def write_docx_layout(source: bytes, doc: CanonicalDocument, result: DocumentResult) -> bytes:
    """The Word download with the source's formatting. Raises LayoutError when the layout cannot
    be rebuilt (the caller then writes the plain Word file)."""
    try:
        pkg = _Package(source, doc, result)
    except (zipfile.BadZipFile, OSError) as exc:
        raise LayoutError("not a Word package") from exc
    names = pkg.names
    kinds = {name: classify_docx_part(name) for name in names}
    read = [name for name, kind in kinds.items() if kind == "read"]
    headers = sorted(n for n in read if n.startswith("word/header"))
    footers = sorted(n for n in read if n.startswith("word/footer"))
    streams = [(n, f"header{i + 1}") for i, n in enumerate(headers)]
    streams.append(("word/document.xml", "body"))
    streams += [(n, n[5:-4]) for n in ("word/footnotes.xml", "word/endnotes.xml") if n in names]
    streams += [(n, f"footer{i + 1}") for i, n in enumerate(footers)]
    roots = {name: pkg.root(name) for name, _ in streams}
    capture = _Capture(Inventory(doc.job_id, "docx", b""))
    for name, part in streams:
        if roots[name] is not None:
            capture.blocks(roots[name], _Story(part, False))
    pkg.style_ids = _style_ids(pkg.root("word/styles.xml") if "word/styles.xml" in names else None)
    numbering = pkg.root("word/numbering.xml") if "word/numbering.xml" in names else None
    pkg.list_ids = _list_ids(numbering)
    pkg.note_ids = {item: _note_ids(roots.get(f"word/{item}s.xml"), item) for item in ("footnote", "endnote")}
    pkg.theme_fonts = _theme_fonts(pkg.root("word/theme/theme1.xml") if "word/theme/theme1.xml" in names else None)
    build = _Builder(pkg, capture.where)

    document = roots["word/document.xml"]
    body = document.find(_w("body")) if document is not None else None
    if body is None:
        raise LayoutError("no body")
    rels = _rels(pkg.root("word/_rels/document.xml.rels") if "word/_rels/document.xml.rels" in names else None)
    parts: dict[str, str] = {}                    # new part name -> XML
    new_rels: list[str] = []
    overrides: list[str] = []
    part_ids: dict[str, str] = {}

    def story_part(target: str, kind: str) -> str | None:
        """A header or footer part rebuilt, once; returns its new relationship id."""
        if target in part_ids:
            return part_ids[target]
        root = roots.get(target)
        if root is None:
            return None
        n = len(part_ids) + 1
        tag = "hdr" if kind == "header" else "ftr"
        file = f"{kind}{n}.xml"
        parts[f"word/{file}"] = f"<w:{tag} {_NS}>{build.blocks(root, in_cell=True)}</w:{tag}>"
        rid = f"rIdS{n}"
        new_rels.append(f'<Relationship Id="{rid}" Type="{_R}/{kind}" Target="{file}"/>')
        overrides.append(f'<Override PartName="/word/{file}" ContentType="{_DOC}.{kind}+xml"/>')
        part_ids[target] = rid
        return rid

    def section(props: ET.Element | None) -> str:
        if props is None:
            return ""
        refs = []
        for ref in props:
            name = _local(ref.tag)
            if name in ("headerReference", "footerReference"):
                target = rels.get(ref.get(f"{{{_R}}}id") or "")
                rid = story_part(target, name[:6]) if target else None
                kind = ref.get(_w("type")) or "default"
                if rid and kind in ("default", "first", "even"):
                    refs.append(f'<w:{name} w:type="{kind}" r:id="{rid}"/>')
        xml = pkg.copy(props, SECTPR, "sectPr")
        if xml.endswith("/>") and xml.startswith("<w:sectPr") and "</w:sectPr>" not in xml:
            return xml[:-2] + ">" + "".join(refs) + "</w:sectPr>"
        return re.sub(r"^<w:sectPr([^>]*)>", lambda m: f"<w:sectPr{m.group(1)}>" + "".join(refs), xml, count=1)

    build.section = section
    content = build.blocks(body) or "<w:p/>"
    # Text read from pictures: the pictures are never in a Word download (D-33), their checked text
    # is, after the body as in the plain writer.
    for unit in doc.units:
        if not unit.hidden and unit.locator.kind == "picture" and pkg.shared.get(unit.unit_id, "").strip():
            content += _plain_paragraph(pkg.shared[unit.unit_id])
    last = section(body.find(_w("sectPr")))
    # A header or footer part that no section names (a file put together by another program) is
    # still text of the document: it becomes the default one when the last section has none.
    for name, part in streams:
        kind = "header" if part.startswith("header") else "footer" if part.startswith("footer") else None
        if kind and name not in part_ids and f'<w:{kind}Reference w:type="default"' not in last:
            rid = story_part(name, kind)
            if rid:
                ref = f'<w:{kind}Reference w:type="default" r:id="{rid}"/>'
                last = re.sub(r"^<w:sectPr([^>]*)>", lambda m: f"<w:sectPr{m.group(1)}>" + ref, last, count=1) \
                    if last else f"<w:sectPr>{ref}</w:sectPr>"
    parts["word/document.xml"] = f"<w:document {_NS}><w:body>{content}{last}</w:body></w:document>"

    for name, tag in (("word/footnotes.xml", "footnotes"), ("word/endnotes.xml", "endnotes")):
        root = roots.get(name)
        if root is None:
            continue
        notes = []
        item = tag[:-1]
        for note in root.findall(_w(item)):
            nid = pkg.note_ids[item].get(note.get(_w("id")) or "")
            if nid is None:
                continue
            kind = note.get(_w("type"))
            attr = f' w:type="{kind}"' if kind in _SEPARATORS else ""
            notes.append(f'<w:{item} w:id="{nid}"{attr}>{build.blocks(note, in_cell=True)}</w:{item}>')
        parts[name] = f"<w:{tag} {_NS}>{''.join(notes)}</w:{tag}>"
        new_rels.append(f'<Relationship Id="rId{tag}" Type="{_R}/{tag}" Target="{tag}.xml"/>')
        overrides.append(f'<Override PartName="/word/{tag}.xml" ContentType="{_DOC}.{tag}+xml"/>')

    parts["word/styles.xml"] = _styles_xml(pkg, pkg.root("word/styles.xml") if "word/styles.xml" in names else None)
    new_rels.append(f'<Relationship Id="rIdStyles" Type="{_R}/styles" Target="styles.xml"/>')
    overrides.append(f'<Override PartName="/word/styles.xml" ContentType="{_DOC}.styles+xml"/>')
    lists = _numbering_xml(pkg, numbering)
    if lists:
        parts["word/numbering.xml"] = lists
        new_rels.append(f'<Relationship Id="rIdNumbering" Type="{_R}/numbering" Target="numbering.xml"/>')
        overrides.append(f'<Override PartName="/word/numbering.xml" ContentType="{_DOC}.numbering+xml"/>')
    parts["word/settings.xml"] = _settings_xml(pkg.root("word/settings.xml") if "word/settings.xml" in names else None)
    new_rels.append(f'<Relationship Id="rIdSettings" Type="{_R}/settings" Target="settings.xml"/>')
    overrides.append(f'<Override PartName="/word/settings.xml" ContentType="{_DOC}.settings+xml"/>')

    missing = [u.unit_id for u in doc.units if not u.hidden and u.locator.kind == "docx_part"
               and u.unit_id in pkg.shared and pkg.shared[u.unit_id].strip() and u.unit_id not in pkg.used_units]
    if missing:
        raise LayoutError("some text was not placed")          # never drop checked text silently

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as package:
        def put(name: str, text: str) -> None:
            package.writestr(zipfile.ZipInfo(name, _FIXED), '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + text)

        put("[Content_Types].xml",
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            f'<Override PartName="/word/document.xml" ContentType="{_DOC}.document.main+xml"/>'
            + "".join(overrides) + "</Types>")
        put("_rels/.rels", f'<Relationships xmlns="{_PKG}"><Relationship Id="rId1" Type="{_R}/officeDocument" '
            'Target="word/document.xml"/></Relationships>')
        put("word/_rels/document.xml.rels", f'<Relationships xmlns="{_PKG}">{"".join(new_rels)}</Relationships>')
        for name in sorted(parts):
            put(name, parts[name])
    return out.getvalue()
