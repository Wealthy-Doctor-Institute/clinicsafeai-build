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

What the attributes of an allowed element may hold is in `documents/_values.py`: a value is a free string in the XML of
any file, so it is written only when Excel can mean it, and number formats are counted anew.
"""

from __future__ import annotations

import colorsys
import io
import re
import zipfile
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape, quoteattr

from contracts import CanonicalDocument, DocumentResult

from ._values import EXCEL, cell_place, cell_range, kept, number_format
from .inventory import Inventory
from .xlsx_adapter import _local, _Workbook, stored_string

_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_SHEET = "application/vnd.openxmlformats-officedocument.spreadsheetml"
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_NUMBER = re.compile(r"-?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d+)?")
_FIXED = (1980, 1, 1, 0, 0, 0)
_FIRST_OWN_FORMAT = 164                 # number formats below are Excel's

# -- allow-lists: element -> allowed children (None: attributes only); their attributes: _values.EXCEL ----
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


def _written(attributes: dict[str, str]) -> str:
    return "".join(f" {name}={quoteattr(value)}" for name, value in attributes.items())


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
            amount = float(tint)
            r, g, b = (int(base[i:i + 2], 16) / 255 for i in (0, 2, 4))
            h, lum, s = colorsys.rgb_to_hls(r, g, b)
            lum = lum * (1 + amount) if amount < 0 else lum * (1 - amount) + amount
            r, g, b = colorsys.hls_to_rgb(h, max(0.0, min(1.0, lum)), s)
            base = "".join(f"{round(v * 255):02X}" for v in (r, g, b))
        return "FF" + base


class _Copier:
    """Elements of the source with the attributes and children they may have. `styles` is the source's style part:
    what refers to a format must find it there, and the workbook's own number formats are counted anew."""

    def __init__(self, theme: _Theme, styles: ET.Element | None) -> None:
        self.theme = theme
        found = styles.findall(f"{_m('numFmts')}/{_m('numFmt')}") if styles is not None else []
        own = dict.fromkeys(f.get("numFmtId", "") for f in found if re.fullmatch(r"[0-9]{1,10}", f.get("numFmtId", "")))
        own = [source for source in own if int(source) >= _FIRST_OWN_FORMAT]
        self.formats = {str(n): str(n) for n in range(_FIRST_OWN_FORMAT)}
        self.formats |= {source: str(n) for n, source in enumerate(own, start=_FIRST_OWN_FORMAT)}

        def count(group: str, item: str) -> int:
            return max(1, len(styles.findall(f"{_m(group)}/{_m(item)}")) if styles is not None else 1)

        cells = count("cellXfs", "xf")
        self.limits = {("xf", "numFmtId"): _FIRST_OWN_FORMAT + len(own), ("xf", "fontId"): count("fonts", "font"),
                       ("xf", "fillId"): count("fills", "fill"), ("xf", "borderId"): count("borders", "border"),
                       ("xf", "xfId"): count("cellStyleXfs", "xf"), ("cellStyle", "xfId"): count("cellStyleXfs", "xf"),
                       ("c", "s"): cells, ("row", "s"): cells, ("col", "style"): cells}

    def attrs(self, element: ET.Element) -> dict[str, str] | None:
        """The attributes that may be written; None when the element says nothing without one that was left out."""
        tag = _local(element.tag)
        found = kept(EXCEL, tag, [(key, self.formats.get(value, "") if key == "numFmtId" else value)
                                  for key, value in element.attrib.items()])
        if found is None:
            return None
        return {key: value for key, value in found
                if (tag, key) not in self.limits or value and int(value) < self.limits[tag, key]}

    def color(self, element: ET.Element, tag: str) -> str:
        found = self.attrs(element) or {}
        rgb = self.theme.rgb(found["theme"], found.get("tint")) if "theme" in found else None
        return f'<{tag} rgb="{rgb}"/>' if rgb else f"<{tag}{_written(found)}/>"

    def copy(self, element: ET.Element, spec: dict | None) -> str:
        tag = _local(element.tag)
        if tag in ("color", "fgColor", "bgColor", "tabColor"):
            return self.color(element, tag)
        attrs = self.attrs(element)
        if attrs is None:
            return ""
        inner = ""
        if spec:
            inner = "".join(self.copy(child, spec[_local(child.tag)]) for child in element
                            if child.tag.startswith(f"{{{_MAIN}}}") and _local(child.tag) in spec)
        return f"<{tag}{_written(attrs)}>{inner}</{tag}>" if inner else f"<{tag}{_written(attrs)}/>"


# Words of Excel's built-in cell style names ("Normal", "Comma [0]", "20% - Accent1", "Heading 1", "Check Cell").
_EXCEL_STYLE_WORDS = frozenset("""normal comma currency percent hyperlink followed note warning text title heading
input output calculation check cell linked total good bad neutral accent explanatory""".split())


def _excel_style_name(name: str) -> bool:
    """A cell style name made of Excel's own words: any other name is free text and is not kept (SEC-11)."""
    words = re.findall(r"[A-Za-z]+|\d+", name)
    numbers = [w for w in words if w.isdigit()]                # "20% - Accent1" has two; more are a number in pieces
    return (len(numbers) <= 2 and len(numbers) < len(words) and len(name) <= 40 and not re.search(r"[^A-Za-z0-9 %\[\]()_-]", name)
            and all(len(w) <= 2 if w.isdigit() else w.lower() in _EXCEL_STYLE_WORDS for w in words))


def _styles(copier: _Copier, root: ET.Element | None) -> str:
    out = [f'<styleSheet xmlns="{_MAIN}">']
    if root is None:
        out.append('<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/>'
                   '</fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="1"><xf/></cellXfs></styleSheet>')
        return "".join(out)
    formats = {}
    for fmt in root.findall(f"{_m('numFmts')}/{_m('numFmt')}"):
        number, code = (copier.attrs(fmt) or {}).get("numFmtId"), fmt.get("formatCode", "General")
        if number:
            formats[number] = code if number_format(code) else "General"
    if formats:
        items = [f'<numFmt numFmtId="{number}" formatCode={quoteattr(code)}/>' for number, code in formats.items()]
        out.append(f'<numFmts count="{len(items)}">{"".join(items)}</numFmts>')
    for group, item, spec in (("fonts", "font", FONT), ("fills", "fill", FILL), ("borders", "border", BORDER)):
        node = root.find(_m(group))
        found = node.findall(_m(item)) if node is not None else []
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
            attrs = copier.attrs(style)
            builtin = attrs.get("builtinId")
            name = style.get("name", "") if builtin and _excel_style_name(style.get("name", "")) else f"Style {n}"
            extra = f' builtinId="{builtin}"' if builtin else ""
            items.append(f'<cellStyle name={quoteattr(name)} xfId="{attrs.get("xfId", "0")}"{extra}/>')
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
    copier = _Copier(_Theme(book.part(theme_name)), styles_root)
    cells_of: dict[tuple[int, int, int], str] = {}
    for unit in doc.units:
        loc = unit.locator
        if not unit.hidden and loc.kind == "xlsx_cell":
            if unit.unit_id not in result.redacted_units:
                raise LayoutError("a cell has no redacted text")
            cells_of[(loc.table, loc.row, loc.col)] = unit.unit_id
    sheets = [e for e in workbook.iter() if _local(e.tag) == "sheet"]
    copier.limits |= {("workbookView", key): len(sheets) for key in ("activeTab", "firstSheet")}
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

    window = workbook.find(f"{_m('bookViews')}/{_m('workbookView')}")
    view = f"<bookViews>{copier.copy(window, None)}</bookViews>" if window is not None else ""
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
            place = cell_place(c.get("r", ""))
            if place is None:
                raise LayoutError("a cell without a reference")
            text, _ = book.value(c, shared, dates, date1904)
            if text is not None and text.strip():
                texts[place[0], place[1] - 1] = (c, text)
    first = min((r for r, _ in texts), default=1)
    out = [f'<worksheet xmlns="{_MAIN}" xmlns:r="{_REL}">']
    wide: dict[int, int] = {}                              # column -> longest redacted value written
    props = root.find(_m("sheetPr"))
    if props is not None:
        inner = "".join(copier.copy(e, None) for e in props if _local(e.tag) in ("tabColor", "outlinePr", "pageSetUpPr"))
        out.append(f"<sheetPr>{inner}</sheetPr>" if inner else "")
    dimension = root.find(_m("dimension"))
    if dimension is not None and cell_range(dimension.get("ref", "")):
        out.append(f'<dimension ref="{dimension.get("ref")}"/>')
    views = root.find(_m("sheetViews"))
    if views is not None:
        items = "".join(copier.copy(v, SHEET_VIEW) for v in views.findall(_m("sheetView")))
        out.append(f"<sheetViews>{items}</sheetViews>" if items else "")
    fmt = root.find(_m("sheetFormatPr"))
    if fmt is not None:
        out.append(copier.copy(fmt, None))
    cols_at = len(out)                                     # columns are written once the values are known
    out.append("<sheetData>")
    for row in rows:
        place = cell_place("A" + row.get("r", ""))
        if place is None:
            raise LayoutError("a row without a number")
        number = place[0]
        cells = []
        for c in row.findall(_m("c")):
            ref = c.get("r", "")
            col = cell_place(ref)[1] - 1
            style = _written(copier.attrs(c))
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
        out.append(f'<row r="{number}"{_written(copier.attrs(row))}>{"".join(cells)}</row>')
    out.append("</sheetData>")
    out.insert(cols_at, _columns(copier, root.find(_m("cols")), wide, _default_width(root)))
    merges = root.find(_m("mergeCells"))
    if merges is not None:
        refs = [m.get("ref", "") for m in merges.findall(_m("mergeCell")) if _two_corners(m.get("ref", ""))]
        if refs:
            out.append(f'<mergeCells count="{len(refs)}">' + "".join(f'<mergeCell ref="{r}"/>' for r in refs)
                       + "</mergeCells>")
    filters = root.find(_m("autoFilter"))
    if filters is not None and _two_corners(filters.get("ref", "")):
        out.append(f'<autoFilter ref="{filters.get("ref")}"/>')
    margins = root.find(_m("pageMargins"))
    if margins is not None:
        out.append(copier.copy(margins, None))
    setup = root.find(_m("pageSetup"))
    if setup is not None:
        out.append(copier.copy(setup, None))
    out.append("</worksheet>")
    return "".join(out)


def _two_corners(ref: str) -> bool:
    return ":" in ref and cell_range(ref)


def _kept_format(book: _Workbook, cell: ET.Element) -> bool:
    """Whether the download writes the number format of this cell as it is (not one with words: `_styles`)."""
    code = book.codes.get(int(cell.get("s", "0")) if (cell.get("s") or "0").isdigit() else 0, "")
    return number_format(code)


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
        xml = copier.copy(col, None)
        if not xml:
            continue
        try:
            lo, hi = int(col.get("min", "0")) - 1, int(col.get("max", "0")) - 1
            width = float(col.get("width", default))
        except ValueError:
            continue
        covered.update(range(lo, hi + 1))
        target = max([width] + [need[c] for c in range(lo, hi + 1) if c in need])
        if target > width + 0.01:
            xml = re.sub(r' width="[^"]*"', "", xml).replace("<col", f'<col width="{target:.2f}" customWidth="1"', 1) \
                if ' customWidth=' not in xml else re.sub(r' width="[^"]*"', f' width="{target:.2f}"', xml)
        items.append(xml)
    for c, width in sorted(need.items()):
        if c not in covered and width > default + 0.01:
            items.append(f'<col min="{c + 1}" max="{c + 1}" width="{width:.2f}" customWidth="1"/>')
    items.sort(key=lambda x: int(re.search(r' min="(\d+)"', x).group(1)) if re.search(r' min="(\d+)"', x) else 0)
    return f"<cols>{''.join(items)}</cols>" if items else ""
