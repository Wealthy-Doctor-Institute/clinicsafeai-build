"""Workbook download that keeps the source's layout (contract 0.7.0, decision D-45).

The download is a new package. Each sheet keeps the positions of its cells and its look, read from
the uploaded workbook through allow-lists; every value is the redacted text of its cell's unit
(`DocumentResult.redacted_units`).

- kept: sheet order (sheets are named Sheet1, Sheet2, ..., never as in the source: a short tab
  name is too little text to check reliably, D-33); cell positions; fonts, fills, borders, alignment and number formats (a number format with words in
  it is written as General); column widths, row heights, merged cells, frozen panes, gridlines,
  zoom, tab colours, filter ranges, page margins and orientation. Theme colours are written out
  as their colours, so no theme part is needed.
- left out: formulas (each cell keeps the value the source showed, redacted), shared formulas,
  comments and notes, defined names, hyperlinks, data validation lists, conditional formats,
  headers and footers, drawings, charts, pictures, tables, pivot tables, external links,
  properties, custom style names, hidden-sheet state (every sheet is visible) and every part not
  named above.

A text cell is written as an inline string, so nothing can run as a formula; a number stays a
number where the source cell was a number and its redacted text is still a plain number, or what the
sheet showed (a time, a filled-in "00482913"). A date cell whose date was cut to its year is written as text, so its date format cannot show the year
as a date. If the layout cannot be rebuilt, `ExportWriter` falls back to the plain workbook writer.
"""

from __future__ import annotations

import colorsys
import copy
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from contracts import CanonicalDocument, DocumentResult

from ._names import known_font
from .inventory import Inventory
from .xlsx_adapter import _CELL, _column, _local, _Workbook, stored_string

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
_FIXED = (1980, 1, 1, 0, 0, 0)
# A number format with literal words ("Patient "@, \P\t) could show text of the source: General.
_FORMAT_TEXT = re.compile(r'"[^"]*[^\W\d_][^"]*"|\\[^\W\d_]')

COLOR = {"rgb", "theme", "tint", "indexed", "auto"}
FONT = {"b": None, "i": None, "u": None, "strike": None, "sz": None, "color": None, "name": None,
        "family": None, "charset": None, "vertAlign": None, "condense": None, "extend": None, "outline": None,
        "shadow": None}
FILL = {"patternFill": {"fgColor": None, "bgColor": None}, "gradientFill": {"stop": {"color": None}}}
_EDGE = {"color": None}
BORDER = {k: _EDGE for k in ("left", "right", "top", "bottom", "diagonal", "start", "end", "vertical", "horizontal")}
XF = {"alignment": None, "protection": None}
SHEET_VIEW = {"pane": None, "selection": None}


class LayoutError(Exception):
    """The source's layout could not be rebuilt; the caller uses the plain writer."""


def _m(name: str) -> str:
    return f"{{{_MAIN}}}{name}"


def _letters(col: int) -> str:
    out = ""
    col += 1
    while col:
        col, rem = divmod(col - 1, 26)
        out = chr(65 + rem) + out
    return out


class _Theme:
    """Theme colours of the source, so that cell and font colours can be written as RGB."""

    ORDER = ("lt1", "dk1", "lt2", "dk2", "accent1", "accent2", "accent3", "accent4", "accent5", "accent6",
             "hlink", "folHlink")

    def __init__(self, root: ET.Element | None) -> None:
        self.colors: list[str | None] = []
        scheme = root.find(f".//{{{_A}}}clrScheme") if root is not None else None
        for name in self.ORDER:
            node = scheme.find(f"{{{_A}}}{name}") if scheme is not None else None
            value = None
            for child in node if node is not None else []:
                tag = _local(child.tag)
                if tag == "srgbClr":
                    value = child.get("val")
                elif tag == "sysClr":
                    value = child.get("lastClr")
            self.colors.append(value.upper() if value and re.fullmatch(r"[0-9A-Fa-f]{6}", value) else None)

    def rgb(self, index: str, tint: str | None) -> str | None:
        try:
            base = self.colors[int(index)]
        except (ValueError, IndexError):
            return None
        if base is None:
            return None
        if tint:
            try:
                amount = float(tint)
            except ValueError:
                amount = 0.0
            r, g, b = (int(base[i:i + 2], 16) / 255 for i in (0, 2, 4))
            h, lum, s = colorsys.rgb_to_hls(r, g, b)
            lum = lum * (1 + amount) if amount < 0 else lum * (1 - amount) + amount
            r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, lum)), s)
            base = "".join(f"{round(v * 255):02X}" for v in (r, g, b))
        return "FF" + base


class _Copier:
    def __init__(self, theme: _Theme) -> None:
        self.theme = theme

    def attrs(self, element: ET.Element, allowed: set[str] | None = None, drop: set[str] = frozenset()) -> str:
        out = []
        for key, value in element.attrib.items():
            if "}" in key:
                continue                                   # r:id and other namespaced attributes
            if (allowed is not None and key not in allowed) or key in drop:
                continue
            out.append(f" {key}={quoteattr(value)}")
        return "".join(out)

    def color(self, element: ET.Element, tag: str) -> str:
        theme, tint = element.get("theme"), element.get("tint")
        if theme is not None:
            rgb = self.theme.rgb(theme, tint)
            if rgb:
                return f'<{tag} rgb="{rgb}"/>'
        return f"<{tag}{self.attrs(element, COLOR)}/>"

    def copy(self, element: ET.Element, spec: dict | None, drop: set[str] = frozenset()) -> str:
        tag = _local(element.tag)
        if tag in ("color", "fgColor", "bgColor", "tabColor"):
            return self.color(element, tag)
        inner = ""
        if spec:
            inner = "".join(self.copy(child, spec[_local(child.tag)]) for child in element
                            if child.tag.startswith(f"{{{_MAIN}}}") and _local(child.tag) in spec)
        attrs = self.attrs(element, None, drop | {"scheme"} if tag == "font" else drop)
        return f"<{tag}{attrs}>{inner}</{tag}>" if inner else f"<{tag}{attrs}/>"


# Words of Excel's built-in cell style names ("Normal", "Comma [0]", "20% - Accent1", "Heading 1", "Check Cell").
_EXCEL_STYLE_WORDS = frozenset("""normal comma currency percent hyperlink followed note warning text title heading
input output calculation check cell linked total good bad neutral accent explanatory""".split())


def _excel_style_name(name: str) -> bool:
    """A cell style name made of Excel's own words: any other name is free text and is not kept (SEC-11)."""
    words = re.findall(r"[A-Za-z]+|\d+", name or "")
    return (bool(words) and len(name) <= 40 and not re.search(r"[^\w %\[\]()-]", name)
            and all(w.isdigit() or w.lower() in _EXCEL_STYLE_WORDS for w in words))


def _known_font_only(font: ET.Element) -> ET.Element:
    """A font with its name left out unless it is a known family: a font name is free text (SEC-11)."""
    out = copy.copy(font)
    for child in list(out):
        if _local(child.tag) == "name" and not known_font(child.get("val")):
            out.remove(child)
    return out


def _styles(copier: _Copier, root: ET.Element | None) -> str:
    out = [f'<styleSheet xmlns="{_MAIN}">']
    if root is None:
        out.append('<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/>'
                   '</fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="1"><xf/></cellXfs></styleSheet>')
        return "".join(out)
    formats = root.find(_m("numFmts"))
    if formats is not None:
        items = []
        for fmt in formats.findall(_m("numFmt")):
            code = fmt.get("formatCode", "General")
            if _FORMAT_TEXT.search(code) or len(code) > 120:
                code = "General"
            items.append(f'<numFmt numFmtId={quoteattr(fmt.get("numFmtId", "0"))} formatCode={quoteattr(code)}/>')
        out.append(f'<numFmts count="{len(items)}">{"".join(items)}</numFmts>')
    for group, item, spec in (("fonts", "font", FONT), ("fills", "fill", FILL), ("borders", "border", BORDER)):
        node = root.find(_m(group))
        found = node.findall(_m(item)) if node is not None else []
        if group == "fonts":
            found = [_known_font_only(e) for e in found]
        items = [copier.copy(e, spec) for e in found]
        if not items:
            items = {"fonts": ["<font/>"], "fills": ['<fill><patternFill patternType="none"/></fill>'],
                     "borders": ["<border/>"]}[group]
        out.append(f'<{group} count="{len(items)}">{"".join(items)}</{group}>')
    for group in ("cellStyleXfs", "cellXfs"):
        node = root.find(_m(group))
        items = [copier.copy(e, XF) for e in (node.findall(_m("xf")) if node is not None else [])] or ["<xf/>"]
        out.append(f'<{group} count="{len(items)}">{"".join(items)}</{group}>')
    styles = root.find(_m("cellStyles"))
    if styles is not None:
        items = []
        for n, style in enumerate(styles.findall(_m("cellStyle")), start=1):
            builtin = style.get("builtinId")
            name = style.get("name", "") if builtin is not None and _excel_style_name(style.get("name", "")) \
                else f"Style {n}"
            extra = f' builtinId="{builtin}"' if builtin is not None and builtin.isdigit() else ""
            items.append(f'<cellStyle name={quoteattr(name)} xfId={quoteattr(style.get("xfId", "0"))}{extra}/>')
        out.append(f'<cellStyles count="{len(items)}">{"".join(items)}</cellStyles>')
    out.append('<dxfs count="0"/>')
    colors = root.find(_m("colors"))
    if colors is not None:
        indexed = colors.find(_m("indexedColors"))
        if indexed is not None:
            items = "".join(f'<rgbColor rgb={quoteattr(c.get("rgb", ""))}/>' for c in indexed.findall(_m("rgbColor"))
                            if re.fullmatch(r"[0-9A-Fa-f]{8}", c.get("rgb", "")))
            out.append(f"<colors><indexedColors>{items}</indexedColors></colors>")
    out.append("</styleSheet>")
    return "".join(out)


def write_xlsx_layout(source: bytes, doc: CanonicalDocument, result: DocumentResult) -> bytes:
    """The workbook download with the source's layout. Raises LayoutError when the layout cannot be
    rebuilt (the caller then writes the plain workbook)."""
    try:
        package = zipfile.ZipFile(io.BytesIO(source))
    except (zipfile.BadZipFile, OSError) as exc:
        raise LayoutError("not a workbook") from exc
    book = _Workbook(package, Inventory(doc.job_id, "xlsx", b""))
    workbook = book.part("xl/workbook.xml")
    if workbook is None:
        raise LayoutError("no workbook part")
    targets = book.relationships("xl/_rels/workbook.xml.rels", "xl/")
    date1904 = any(_local(e.tag) == "workbookPr" and e.get("date1904") in ("1", "true") for e in workbook.iter())
    shared = book.shared_strings()
    dates = book.date_styles()
    styles_root = book.part("xl/styles.xml")
    theme_name = next((t for t in targets.values() if t.startswith("xl/theme/")), "xl/theme/theme1.xml")
    copier = _Copier(_Theme(book.part(theme_name)))
    cells_of: dict[tuple[int, int, int], str] = {}
    for unit in doc.units:
        loc = unit.locator
        if not unit.hidden and loc.kind == "xlsx_cell":
            if unit.unit_id not in result.redacted_units:
                raise LayoutError("a cell has no redacted text")
            cells_of[(loc.table, loc.row, loc.col)] = unit.unit_id
    sheets = [e for e in workbook.iter() if _local(e.tag) == "sheet"]
    placed: set[str] = set()
    parts: dict[str, str] = {}
    entries = []
    for index, sheet in enumerate(sheets):
        rid = next((v for k, v in sheet.attrib.items() if _local(k) == "id"), None)
        target = targets.get(rid or "")
        root = book.part(target) if target else None
        if root is None:
            raise LayoutError("a sheet could not be read")
        xml = _sheet(copier, root, index, cells_of, result, book, shared, dates, date1904, placed)
        file = f"sheet{index + 1}.xml"
        parts[f"xl/worksheets/{file}"] = xml
        entries.append((f"Sheet{index + 1}", index))
    if set(cells_of.values()) - placed:
        raise LayoutError("some cells were not placed")          # never drop checked text silently

    views = workbook.find(_m("bookViews"))
    view = ""
    if views is not None and views.find(_m("workbookView")) is not None:
        v = views.find(_m("workbookView"))
        view = f'<bookViews><workbookView{copier.attrs(v, {"activeTab", "firstSheet", "tabRatio"})}/></bookViews>'
    props = '<workbookPr date1904="1"/>' if date1904 else ""
    sheet_list = "".join(f'<sheet name={quoteattr(name)} sheetId="{i + 1}" r:id="rIdSheet{i + 1}"/>' for name, i in entries)
    parts["xl/workbook.xml"] = (f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}">{props}{view}<sheets>{sheet_list}</sheets>'
                                "</workbook>")
    parts["xl/styles.xml"] = _styles(copier, styles_root)
    rels = "".join(f'<Relationship Id="rIdSheet{i + 1}" Type="{_REL}/worksheet" Target="worksheets/sheet{i + 1}.xml"/>'
                   for _, i in entries)
    parts["xl/_rels/workbook.xml.rels"] = (f'<Relationships xmlns="{_PKG}">{rels}<Relationship Id="rIdStyles" '
                                           f'Type="{_REL}/styles" Target="styles.xml"/></Relationships>')
    overrides = "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="{_SHEET}.worksheet+xml"/>'
                        for _, i in entries)
    parts["[Content_Types].xml"] = (
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{_SHEET}.sheet.main+xml"/>'
        f'<Override PartName="/xl/styles.xml" ContentType="{_SHEET}.styles+xml"/>{overrides}</Types>')
    parts["_rels/.rels"] = (f'<Relationships xmlns="{_PKG}"><Relationship Id="rId1" Type="{_REL}/officeDocument" '
                            'Target="xl/workbook.xml"/></Relationships>')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("[Content_Types].xml", "_rels/.rels", *sorted(n for n in parts if n not in ("[Content_Types].xml", "_rels/.rels"))):
            z.writestr(zipfile.ZipInfo(name, _FIXED), '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n' + parts[name])
    return out.getvalue()


def _sheet(copier: _Copier, root: ET.Element, index: int, cells_of: dict, result: DocumentResult, book: _Workbook,
           shared: list[str], dates: set[int], date1904: bool, placed: set[str]) -> str:
    data = root.find(_m("sheetData"))
    rows = list(data.findall(_m("row"))) if data is not None else []
    texts: dict[tuple[int, int], tuple[ET.Element, str]] = {}
    for row in rows:
        for c in row.findall(_m("c")):
            match = _CELL.match(c.get("r", ""))
            if not match:
                raise LayoutError("a cell without a reference")
            text, _ = book.value(c, shared, dates, date1904)
            if text is not None and text.strip():
                texts[(int(match.group(2)), _column(match.group(1)))] = (c, text)
    first = min((r for r, _ in texts), default=1)
    out = [f'<worksheet xmlns="{_MAIN}" xmlns:r="{_REL}">']
    wide: dict[int, int] = {}                              # column -> longest redacted value written
    props = root.find(_m("sheetPr"))
    if props is not None:
        inner = "".join(copier.copy(e, None) for e in props if _local(e.tag) in ("tabColor", "outlinePr", "pageSetUpPr"))
        out.append(f"<sheetPr>{inner}</sheetPr>" if inner else "")
    dimension = root.find(_m("dimension"))
    if dimension is not None and re.fullmatch(r"[A-Z]{1,3}\d+(?::[A-Z]{1,3}\d+)?", dimension.get("ref", "")):
        out.append(f'<dimension ref="{dimension.get("ref")}"/>')
    views = root.find(_m("sheetViews"))
    if views is not None:
        items = [copier.copy(v, SHEET_VIEW) for v in views.findall(_m("sheetView"))]
        out.append(f"<sheetViews>{''.join(items)}</sheetViews>" if items else "")
    fmt = root.find(_m("sheetFormatPr"))
    if fmt is not None:
        out.append(copier.copy(fmt, None))
    cols_at = len(out)                                     # columns are written once the values are known
    out.append("<sheetData>")
    for row in rows:
        try:
            number = int(row.get("r", "0"))
        except ValueError:
            raise LayoutError("a row without a number") from None
        cells = []
        for c in row.findall(_m("c")):
            ref = c.get("r", "")
            match = _CELL.match(ref)
            col = _column(match.group(1))
            style = f' s="{c.get("s")}"' if (c.get("s") or "").isdigit() else ""
            found = texts.get((number, col))
            if found is None:
                cells.append(f'<c r="{ref}"{style}/>')         # an empty cell keeps its borders and fill
                continue
            source_cell, before = found
            unit_id = cells_of.get((index, number - first, col))
            if unit_id is None:
                raise LayoutError("a cell with a value has no unit")
            placed.add(unit_id)
            value = result.redacted_units[unit_id]
            if len(value) > len(before) and "\n" not in value:      # only what got longer (a code)
                wide[col] = max(wide.get(col, 0), len(value))
            cells.append(_cell(ref, style, source_cell, value, dates, same=value == before and _kept_format(book, source_cell)))
        out.append(f'<row r="{number}"{copier.attrs(row, {"ht", "customHeight", "s", "customFormat", "outlineLevel", "collapsed"})}>'
                   f'{"".join(cells)}</row>')
    out.append("</sheetData>")
    out.insert(cols_at, _columns(copier, root.find(_m("cols")), wide, _default_width(root)))
    merges = root.find(_m("mergeCells"))
    if merges is not None:
        refs = [m.get("ref", "") for m in merges.findall(_m("mergeCell"))
                if re.fullmatch(r"[A-Z]{1,3}\d+:[A-Z]{1,3}\d+", m.get("ref", ""))]
        if refs:
            out.append(f'<mergeCells count="{len(refs)}">' + "".join(f'<mergeCell ref="{r}"/>' for r in refs)
                       + "</mergeCells>")
    filters = root.find(_m("autoFilter"))
    if filters is not None and re.fullmatch(r"[A-Z]{1,3}\d+:[A-Z]{1,3}\d+", filters.get("ref", "")):
        out.append(f'<autoFilter ref="{filters.get("ref")}"/>')
    margins = root.find(_m("pageMargins"))
    if margins is not None:
        out.append(copier.copy(margins, None))
    setup = root.find(_m("pageSetup"))
    if setup is not None:
        out.append(f"<pageSetup{copier.attrs(setup, {'orientation', 'paperSize', 'scale', 'fitToWidth', 'fitToHeight'})}/>")
    out.append("</worksheet>")
    return "".join(out)


def _kept_format(book: _Workbook, cell: ET.Element) -> bool:
    """Whether the download writes the number format of this cell as it is (not one with words: `_styles`)."""
    code = book.codes.get(int(cell.get("s", "0")) if (cell.get("s") or "0").isdigit() else 0, "")
    return not _FORMAT_TEXT.search(code) and len(code) <= 120


def _cell(ref: str, style: str, source: ET.Element, text: str, dates: set[int], same: bool = False) -> str:
    text = _NOT_XML.sub(" ", text)
    kind = source.get("t", "n")
    if kind == "n" and same:                               # shown as it was: the same number under the same format
        stored = next((e.text for e in source if _local(e.tag) == "v"), None) or ""
        if _NUMBER.fullmatch(stored):
            return f'<c r="{ref}"{style}><v>{stored}</v></c>'
    try:
        dated = int(source.get("s", "0")) in dates
    except ValueError:
        dated = False
    if kind == "n" and not dated and _NUMBER.fullmatch(text):
        return f'<c r="{ref}"{style}><v>{text}</v></c>'
    if kind == "b" and text in ("TRUE", "FALSE"):
        return f'<c r="{ref}"{style} t="b"><v>{1 if text == "TRUE" else 0}</v></c>'
    if not text:
        return f'<c r="{ref}"{style}/>'
    return f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{escape(stored_string(text))}</t></is></c>'


def _default_width(root: ET.Element) -> float:
    fmt = root.find(_m("sheetFormatPr"))
    try:
        return float(fmt.get("defaultColWidth", fmt.get("baseColWidth", 8.43))) if fmt is not None else 8.43
    except ValueError:
        return 8.43


def _columns(copier: _Copier, cols: ET.Element | None, wide: dict[int, int], default: float) -> str:
    """The source's column widths, each widened where a code is longer than what fitted before, so a
    code is never cut off in its cell (D-45)."""
    need = {c: n + 2.0 for c, n in wide.items()}
    items, covered = [], set()
    for col in cols.findall(_m("col")) if cols is not None else []:
        try:
            lo, hi = int(col.get("min", "0")) - 1, int(col.get("max", "0")) - 1
            width = float(col.get("width", default))
        except ValueError:
            continue
        covered.update(range(lo, hi + 1))
        target = max([width] + [need[c] for c in range(lo, hi + 1) if c in need])
        xml = copier.copy(col, None)
        if target > width + 0.01:
            xml = re.sub(r' width="[^"]*"', "", xml).replace("<col", f'<col width="{target:.2f}" customWidth="1"', 1) \
                if ' customWidth=' not in xml else re.sub(r' width="[^"]*"', f' width="{target:.2f}"', xml)
        items.append(xml)
    for c, width in sorted(need.items()):
        if c not in covered and width > default + 0.01:
            items.append(f'<col min="{c + 1}" max="{c + 1}" width="{width:.2f}" customWidth="1"/>')
    items.sort(key=lambda x: int(re.search(r' min="(\d+)"', x).group(1)) if re.search(r' min="(\d+)"', x) else 0)
    return f"<cols>{''.join(items)}</cols>" if items else ""
