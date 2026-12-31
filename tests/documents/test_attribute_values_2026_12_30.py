"""Values of the attributes a Word or Excel download takes over (R5.2, SEC-11, CLAUDE.md invariant 9), after the outside
review of 2026-12-30: the elements and attributes of a layout went through an allow-list, their values did not, so a name or
record number written as a style, a colour or a setting reached the download with nobody having seen it.

The sweeps below go over the allow-lists of the writers themselves: an element or attribute added there later is tried here
without a change to this file. Synthetic data only."""
import io
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import DocxAdapter, PdfAdapter, XlsxAdapter
from documents import docx_layout as word
from documents import xlsx_layout as excel
from documents._values import EXCEL, WORD, number_format
from documents.docx_layout import write_docx_layout
from documents.export import DocumentWriter
from documents.pdf_layout import write_pdf_layout
from documents.xlsx_layout import write_xlsx_layout
from tests.fixtures.synthetic import generate as g

CANARIES = {"name and record number": "MARIA GONZALEZ 4482913", "one word": "GONZALEZ", "record number": "4482913",
            "date of birth": "1961-03-14", "phone": "(419) 555-0182"}
NEEDLES = ("GONZALEZ", "MARIAGONZA", "4482913", "1961-03-14", "555-0182")
TEXT = "Rest and ice."
# Tried on every element, whether or not the writers know them there; and a name for an attribute of its own.
COMMON = ("val", "name", "id", "uri", "type", "color", "patient")
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = f'xmlns:w="{word._W}" xmlns:r="{R}"'


def checked(adapter, data: bytes):
    doc = adapter.read(data, "job-v")
    assert not doc.unsupported, doc.unsupported
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    return doc, engine.process_document(doc)


def parts_of(data: bytes) -> dict[str, str]:
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        return {name: package.read(name).decode("utf-8") for name in package.namelist()}


def survivors(data: bytes) -> list[str]:
    """Where a canary is in a package: "part: parent/element@attribute", once each."""
    found = {f"part name {name}" for name in parts_of(data) if any(n in name for n in NEEDLES)}

    def look(part: str, element: ET.Element, parent: str) -> None:
        place = f"{parent}/{element.tag.rsplit('}', 1)[-1]}"
        for name, value in element.attrib.items():
            if any(n in name or n in value for n in NEEDLES):
                found.add(f"{part}: {place}@{name.rsplit('}', 1)[-1]}")
        if any(n in (element.text or "") + (element.tail or "") for n in NEEDLES):
            found.add(f"{part}: {place} text")
        for child in element:
            look(part, child, place.rsplit("/", 1)[-1])

    for part, text in parts_of(data).items():
        look(part, ET.fromstring(text.split("?>", 1)[1]), "")
    return sorted(found)


def paths(spec: dict | None, at: tuple = ()):
    """The path of every element of an allow-list."""
    for name, children in (spec or {}).items():
        yield (*at, name)
        yield from paths(children, (*at, name))


def given(table: dict, element: str, canary: str, prefix: str) -> list[str]:
    """The canary as each attribute of an element, one at a time."""
    names = dict.fromkeys((*table.get(element, {}), *COMMON))
    return [f" {prefix}{name}={quoteattr(canary)}" for name in names] + [f' {prefix}GONZALEZ4482913="1"']


def chains(table: dict, spec: dict, canary: str, prefix: str = "") -> str:
    """Every element of an allow-list, in its place, once for every attribute."""
    out = []
    for path in paths(spec):
        for attribute in given(table, path[-1], canary, prefix):
            inner = f"<{prefix}{path[-1]}{attribute}/>"
            for name in reversed(path[:-1]):
                inner = f"<{prefix}{name}>{inner}</{prefix}{name}>"
            out.append(inner)
    return "".join(out)


# -- Word: every attribute the writer can let through ---------------------------------------------------------
def w_chains(spec: dict, canary: str) -> str:
    return chains(WORD, spec, canary, "w:")


def every(element: str, canary: str) -> str:
    """The canary as every attribute of one element."""
    return "".join(given(WORD, element, canary, "w:"))


def paragraph(canary: str, extra: str = "") -> str:
    return (f'<w:p><w:pPr{every("pPr", canary)}>{w_chains(word.PPR, canary)}{extra}</w:pPr>'
            f'<w:r><w:rPr{every("rPr", canary)}>{w_chains(word.RPR, canary)}</w:rPr><w:t>{TEXT}</w:t></w:r></w:p>')


def section(canary: str) -> str:
    return f'<w:sectPr{every("sectPr", canary)}>{w_chains(word.SECTPR, canary)}</w:sectPr>'


def package(body: str, **parts: str) -> bytes:
    """A Word file of `body` and other parts, with the relationships they need."""
    rels = "".join(f'<Relationship Id="rId{n}" Type="{R}/{re.sub("[0-9]", "", n)}" Target="{n}.xml"/>' for n in parts)
    xml = {f"word/{name}.xml": g._XML + text for name, text in parts.items()}
    return g.build_docx({"word/document.xml": g._XML + f"<w:document {NS}><w:body>{body}</w:body></w:document>", **xml,
                         "word/_rels/document.xml.rels": g._XML + f'<Relationships xmlns="{PKG}">{rels}</Relationships>'})


def story(tag: str, inner: str) -> str:
    return f"<w:{tag} {NS}>{inner}</w:{tag}>"


def in_table(canary: str) -> bytes:
    columns = "".join(f"<w:gridCol{a}/>" for a in given(WORD, "gridCol", canary, "w:"))
    return package(f'<w:tbl><w:tblPr{every("tblPr", canary)}>{w_chains(word.TBLPR, canary)}</w:tblPr><w:tblGrid>{columns}</w:tblGrid>'
                   f'<w:tr{every("tr", canary)}><w:trPr>{w_chains(word.TRPR, canary)}</w:trPr>'
                   f'<w:tc><w:tcPr>{w_chains(word.TCPR, canary)}</w:tcPr>{paragraph(canary)}</w:tc></w:tr></w:tbl>')


def in_notes(canary: str) -> bytes:
    """Notes numbered and typed with the canary, and the references to them."""
    refs = f"<w:r><w:footnoteReference w:id={quoteattr(canary)}/><w:endnoteReference w:id={quoteattr(canary)}/><w:t>{TEXT}</w:t></w:r>"
    number = quoteattr(canary) if canary.isdigit() else '"2"'         # a note no reference can name is refused, not written
    notes = {kind: story(f"{kind}s", f'<w:{kind} w:id="1" w:type={quoteattr(canary)}>{paragraph(canary)}</w:{kind}>'
                                     f"<w:{kind} w:id={number}>{paragraph(canary)}</w:{kind}>") for kind in ("footnote", "endnote")}
    return package(f"<w:p>{refs}</w:p>", footnotes=notes["footnote"], endnotes=notes["endnote"])


def in_styles(canary: str) -> bytes:
    q = quoteattr(canary)
    styles = [f'<w:docDefaults><w:rPrDefault{every("rPrDefault", canary)}><w:rPr>{w_chains(word.RPR, canary)}</w:rPr></w:rPrDefault>'
              f"<w:pPrDefault><w:pPr>{w_chains(word.PPR, canary)}</w:pPr></w:pPrDefault></w:docDefaults>",
              f'<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/>{w_chains(word.STYLE, canary)}</w:style>',
              f"<w:style w:type={q} w:default={q} w:customStyle={q} w:patient={q} w:styleId={q}><w:name w:val={q}/></w:style>",
              f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:name w:val={q}/></w:style>',
              f'<w:style w:type="paragraph" w:styleId={q}><w:name w:val="heading 2"/></w:style>',
              f'<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val={q}/></w:style>']
    return package(f"<w:p><w:pPr><w:pStyle w:val={q}/></w:pPr><w:r><w:t>{TEXT}</w:t></w:r></w:p>", styles=story("styles", "".join(styles)))


def in_styles_nobody_defines(canary: str) -> bytes:
    q = quoteattr(canary)
    return package(f"<w:tbl><w:tblPr><w:tblStyle w:val={q}/></w:tblPr><w:tr><w:tc><w:p><w:pPr><w:pStyle w:val={q}/></w:pPr>"
                   f"<w:r><w:rPr><w:rStyle w:val={q}/></w:rPr><w:t>{TEXT}</w:t></w:r></w:p></w:tc></w:tr></w:tbl>")


def in_lists(canary: str) -> bytes:
    q = quoteattr(canary)
    level = w_chains(word.LEVEL, canary)
    levels = "".join(f"<w:lvl{a}><w:lvlText w:val={q}/></w:lvl>" for a in given(WORD, "lvl", canary, "w:"))
    numbering = (f'<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0">{level}</w:lvl>{levels}'
                 + w_chains(dict.fromkeys(("multiLevelType", "styleLink", "numStyleLink", "nsid", "tmpl", "name")), canary) + "</w:abstractNum>"
                 f'<w:abstractNum w:abstractNumId={q}><w:lvl w:ilvl="0"><w:numFmt w:val={q}/></w:lvl></w:abstractNum>'
                 f'<w:num w:numId="1"><w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl={q}><w:startOverride w:val={q}/></w:lvlOverride>'
                 f'<w:lvlOverride w:ilvl="0">{w_chains({"startOverride": None}, canary)}<w:lvl w:ilvl="0">{level}</w:lvl></w:lvlOverride></w:num>'
                 f"<w:num w:numId={q}><w:abstractNumId w:val={q}/></w:num>")
    body = "".join(f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val={n}/></w:numPr></w:pPr><w:r><w:t>{TEXT}</w:t></w:r></w:p>'
                   for n in ('"1"', q))
    return package(body, numbering=story("numbering", numbering))


def in_settings(canary: str) -> bytes:
    q = quoteattr(canary)
    word_uri = "http://schemas.microsoft.com/office/word"
    one_word = quoteattr(re.sub(r"\W", "", canary)[:10])                # what the writer took for a value until 2026-12-30
    items = "".join(f"<w:compatSetting w:name={n} w:uri={u} w:val={v}/>" for n, u, v in (
        (q, q, q), (q, f'"{word_uri}"', '"1"'), ('"compatibilityMode"', q, '"15"'), ('"compatibilityMode"', f'"{word_uri}"', q),
        (one_word, f'"{word_uri}"', '"1"'), ('"compatibilityMode"', one_word, '"15"'), ('"compatibilityMode"', f'"{word_uri}"', one_word)))
    settings = (f"<w:defaultTabStop w:val={q}/><w:evenAndOddHeaders w:val={q}/><w:themeFontLang w:val={q}/><w:decimalSymbol w:val={q}/>"
                f"<w:compat>{items}</w:compat>")
    return package(f"<w:p><w:r><w:t>{TEXT}</w:t></w:r></w:p>", settings=story("settings", settings))


def in_headers(canary: str) -> bytes:
    refs = "".join(f'<w:{kind}Reference w:type={t} r:id="rId{kind}1"/>' for kind in ("header", "footer") for t in ('"default"', quoteattr(canary)))
    return package(f"<w:p><w:r><w:t>{TEXT}</w:t></w:r></w:p><w:sectPr>{refs}</w:sectPr>",
                   header1=story("hdr", paragraph(canary)), footer1=story("ftr", paragraph(canary)))


WORD_PLACES = {
    "paragraph": lambda c: package(paragraph(c) + section(c)),
    "section break": lambda c: package(paragraph(c, section(c)) + f"<w:p><w:r><w:t>{TEXT}</w:t></w:r></w:p>"),
    "table": in_table, "header and footer": in_headers, "notes": in_notes, "styles": in_styles,
    "styles nobody defines": in_styles_nobody_defines, "lists": in_lists, "settings": in_settings,
}


@pytest.mark.parametrize("canary", CANARIES.values(), ids=CANARIES)
@pytest.mark.parametrize("place", WORD_PLACES)
def test_sec11_no_attribute_of_a_word_file_carries_free_text_into_the_download(place, canary):
    data = WORD_PLACES[place](canary)
    out = write_docx_layout(data, *checked(DocxAdapter(), data))
    assert TEXT in "".join(parts_of(out).values())
    assert survivors(out) == []


# -- Excel: every attribute the writer can let through --------------------------------------------------------
def x_given(element: str, canary: str) -> str:
    return "".join(f"<{element}{a}/>" for a in given(EXCEL, element, canary, ""))


def workbook(canary: str) -> bytes:
    q = quoteattr(canary)
    font = chains(EXCEL, excel.FONT, canary)
    xfs = x_given("xf", canary) + f"<xf>{chains(EXCEL, excel.XF, canary)}</xf>" + '<xf numFmtId="164"/><xf numFmtId="165"/>'
    codes = [canary, f'"{canary}"@', f'0"{canary}"', f"[${canary}-409]0", f"[<{canary}]0;0", "".join("\\" + ch for ch in canary),
             "".join("_" + ch for ch in canary), f"0;{canary}"]
    formats = "".join(f"<numFmt numFmtId=\"{n}\" formatCode={quoteattr(code)}/>" for n, code in enumerate(codes, 164))
    styles = (f"<styleSheet xmlns=\"{g._XL}\"><numFmts>{formats}<numFmt numFmtId={q} formatCode=\"0.0\"/></numFmts>"
              f"<fonts><font>{font}</font></fonts><fills><fill>{chains(EXCEL, excel.FILL, canary)}</fill></fills>"
              f'<borders>{x_given("border", canary)}<border>{chains(EXCEL, excel.BORDER, canary)}</border></borders>'
              f"<cellStyleXfs>{xfs}</cellStyleXfs><cellXfs>{xfs}</cellXfs>"
              f'<cellStyles><cellStyle name={q} xfId="0" builtinId="0"/><cellStyle name="Normal" xfId={q} builtinId={q}/>'
              f'<cellStyle name={quoteattr("Normal " + canary)} xfId="0" builtinId="0"/></cellStyles>'
              f"<colors><indexedColors><rgbColor rgb={q}/></indexedColors></colors></styleSheet>")
    theme = (f'<a:theme xmlns:a="{excel._A}" name={q}><a:themeElements><a:clrScheme name={q}><a:lt1><a:srgbClr val={q}/></a:lt1><a:dk1>'
             f'<a:sysClr val={q} lastClr={q}/></a:dk1><a:accent1><a:srgbClr val="4472C4"/></a:accent1></a:clrScheme></a:themeElements></a:theme>')
    book = (f'<workbook xmlns="{g._XL}" xmlns:r="{R}"><workbookPr codeName={q}/><bookViews>'
            f'<workbookView {"".join(given(EXCEL, "workbookView", canary, ""))}/></bookViews><sheets>'
            + "".join(f'<sheet name={quoteattr(canary[:31])} sheetId="{n + 1}" r:id="rId{n + 1}"/>' for n in range(SHEETS)) + "</sheets></workbook>")
    return g.build_xlsx([(f"Sheet{n + 1}", g._XML + sheet(canary, n), False) for n in range(SHEETS)],
                        {"xl/styles.xml": g._XML + styles, "xl/theme/theme1.xml": g._XML + theme, "xl/workbook.xml": g._XML + book})


ONCE = ("tabColor", "outlinePr", "pageSetUpPr", "sheetFormatPr", "pageMargins", "pageSetup")       # the writer reads the first of each
SHEETS = max(len(given(EXCEL, element, "", "")) for element in ONCE)


def sheet(canary: str, n: int) -> str:
    """A sheet with the canary as the n-th attribute of what a sheet has once, and as every attribute of the rest."""
    q = quoteattr(canary)
    once = {e: f"<{e}{(given(EXCEL, e, canary, '') * SHEETS)[n]}/>" for e in ONCE}
    columns = "".join(f'<col min="1" max="1"{a}/>' for a in given(EXCEL, "col", canary, "") if not a.startswith((" min", " max")))
    on_rows, on_cells = given(EXCEL, "row", canary, ""), given(EXCEL, "c", canary, "")
    rows = "".join(f'<row r="{r}"{a}><c r="A{r}" t="inlineStr"{b}><is><t>{TEXT}</t></is></c><c r="B{r}"{b}/></row>'
                   for r, (a, b) in enumerate(zip(on_rows, on_cells * len(on_rows)), start=1))
    return (f'<worksheet xmlns="{g._XL}"><sheetPr codeName={q}>{once["tabColor"]}{once["outlinePr"]}{once["pageSetUpPr"]}'
            f"<tabColor theme=\"4\" tint={q}/></sheetPr><dimension ref={q}/><sheetViews>{x_given('sheetView', canary)}"
            f'<sheetView workbookViewId="0">{chains(EXCEL, excel.SHEET_VIEW, canary)}</sheetView></sheetViews>{once["sheetFormatPr"]}'
            f'<cols><col min={q} max={q} width="9"/>{columns}</cols><sheetData>{rows}</sheetData><autoFilter ref={q}/>'
            f'<mergeCells><mergeCell ref={q}/></mergeCells>{once["pageMargins"]}{once["pageSetup"]}</worksheet>')


@pytest.mark.parametrize("canary", CANARIES.values(), ids=CANARIES)
def test_sec11_no_attribute_of_a_workbook_carries_free_text_into_the_download(canary):
    data = workbook(canary)
    out = write_xlsx_layout(data, *checked(XlsxAdapter(), data))
    assert TEXT in "".join(parts_of(out).values())
    assert survivors(out) == []


# -- the tables and the allow-lists belong together -----------------------------------------------------------
WORD_LISTS = {"pPr": word.PPR, "rPr": word.RPR, "sectPr": word.SECTPR, "tblPr": word.TBLPR, "trPr": word.TRPR, "tcPr": word.TCPR,
              "style": word.STYLE, "lvl": word.LEVEL}
EXCEL_LISTS = {"font": excel.FONT, "fill": excel.FILL, "border": excel.BORDER, "xf": excel.XF, "sheetView": excel.SHEET_VIEW}
HOLDERS = {"numPr", "pBdr", "tabs", "rPr", "pPr", "tblPr", "trPr", "tcPr", "footnotePr", "endnotePr", "tblBorders", "tblCellMar", "tcBorders",
           "tcMar", "name", "lvlText"}                 # elements with children only, and two the writer writes itself


@pytest.mark.parametrize("table, lists", [(WORD, WORD_LISTS), (EXCEL, EXCEL_LISTS)], ids=["Word", "Excel"])
def test_sec11_every_element_of_an_allow_list_has_its_attributes_decided(table, lists):
    undecided = {path[-1] for spec in lists.values() for path in paths(spec)} - set(table) - HOLDERS
    assert undecided == set()


@pytest.mark.parametrize("table", [WORD, EXCEL], ids=["Word", "Excel"])
def test_sec11_no_rule_of_a_table_takes_free_text(table):
    free = ["MARIA GONZALEZ", "Maria", "Gonzalez", "GONZALEZ, MARIA", "Okafor", "Liu", "李明", "MRN 4482913", "4482913", "44829130",
            "1961-03-14", "03/14/1961", "(419) 555-0182", "419-555-0182", "m.gonzalez@example.org", "https://portal.example.org/p/4482913",
            "123 Main St", "Normal 4482913", "single Gonzalez", "single\nGonzalez", "\u0664\u0664\u0668\u0662"]
    taken = [(element, name, text) for element, rules in table.items() for name, fits in rules.items() for text in free if fits(text)]
    # Eight digits can be a colour with its transparency, and there is no telling.
    assert [t for t in taken if t[2] != "44829130" or t[1] != "rgb"] == []


# -- ordinary values stay as they were --------------------------------------------------------------------------
# As Word, LibreOffice and Google Docs write them. Together they have every attribute of the table, besides the plain
# yes-or-no ones, which `yes_or_no` adds.
EDGE = 'w:val="single" w:sz="4" w:space="0" w:color="auto"'
P = """<w:pStyle w:val="Heading1"/><w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr>
<w:pBdr><w:top w:val="thinThickSmallGap" w:sz="24" w:space="1" w:color="2F5496" w:themeColor="accent1" w:themeTint="99" w:themeShade="BF"/>
<w:bottom w:val="single" w:sz="6" w:space="1" w:color="auto" w:shadow="1" w:frame="0"/><w:between w:val="nil"/><w:bar w:val="none" w:sz="0"/></w:pBdr>
<w:shd w:val="clear" w:color="auto" w:fill="DDE6E8" w:themeFill="background1" w:themeFillShade="D9" w:themeFillTint="33"/>
<w:shd w:val="pct15" w:color="FF0000" w:themeColor="text2" w:themeTint="33" w:themeShade="80" w:fill="auto"/>
<w:tabs><w:tab w:val="clear" w:pos="720"/><w:tab w:val="right" w:leader="dot" w:pos="9025.511811023622"/><w:tab w:val="num" w:pos="-360"/></w:tabs>
<w:spacing w:before="120" w:beforeAutospacing="0" w:after="160" w:afterAutospacing="1" w:line="259" w:lineRule="auto"/>
<w:spacing w:beforeLines="50" w:afterLines="100" w:line="-240" w:lineRule="exact"/>
<w:ind w:left="720.0000000000001" w:right="-15" w:hanging="359.9999999999999"/><w:ind w:start="0.5in" w:end="1.27cm" w:firstLine="0"/>
<w:ind w:startChars="100" w:endChars="0" w:leftChars="200" w:rightChars="-10" w:hangingChars="50" w:firstLineChars="0"/>
<w:jc w:val="both"/><w:jc w:val="start"/><w:textDirection w:val="btLr"/><w:textAlignment w:val="baseline"/><w:outlineLvl w:val="9"/>"""
CHARACTERS = """<w:rStyle w:val="Heading1Char"/><w:rFonts w:ascii="Times New Roman" w:hAnsi="Calibri" w:eastAsia="SimSun" w:cs="Arial" w:hint="eastAsia"/>
<w:rFonts w:ascii="Georgia" w:cstheme="minorBidi"/><w:color w:val="C00000"/><w:color w:val="auto" w:themeColor="accent6" w:themeTint="66" w:themeShade="80"/>
<w:spacing w:val="-10"/><w:w w:val="90"/><w:w w:val="90%"/><w:kern w:val="28"/><w:position w:val="-6"/><w:sz w:val="22"/><w:szCs w:val="21"/>
<w:highlight w:val="darkYellow"/><w:u w:val="dashLongHeavy" w:color="FF0000" w:themeColor="hyperlink" w:themeTint="80" w:themeShade="40"/>
<w:effect w:val="none"/><w:bdr w:val="dotted" w:sz="4" w:space="0" w:color="auto"/><w:shd w:val="pct12" w:color="auto" w:fill="FFFFFF"/>
<w:vertAlign w:val="superscript"/><w:em w:val="underDot"/><w:lang w:val="en-US" w:eastAsia="zh-CN" w:bidi="ar-SA"/>
<w:lang w:val="es-ES_tradnl" w:eastAsia="x-none" w:bidi="he-IL"/><w:lang w:val="sr-Latn-RS"/><w:lang w:val="es-419"/>"""
SECTIONS = """<w:footnotePr><w:pos w:val="beneathText"/><w:numFmt w:val="lowerRoman"/><w:numStart w:val="3"/><w:numRestart w:val="eachPage"/></w:footnotePr>
<w:type w:val="continuous"/><w:pgSz w:w="15840" w:h="12240" w:orient="landscape" w:code="1"/>
<w:pgMar w:top="1440" w:right="1440" w:bottom="-1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/>
<w:pgBorders w:zOrder="back" w:display="firstPage" w:offsetFrom="page"><w:left w:val="apples" w:sz="12" w:space="24" w:color="auto"/></w:pgBorders>
<w:lnNumType w:countBy="5" w:start="1" w:distance="360" w:restart="newSection"/><w:pgNumType w:fmt="lowerRoman" w:start="1" w:chapStyle="1" w:chapSep="enDash"/>
<w:cols w:num="2" w:sep="1" w:space="720" w:equalWidth="0"><w:col w:w="4320" w:space="720"/><w:col w:w="4320"/></w:cols>
<w:vAlign w:val="both"/><w:textDirection w:val="lrTb"/><w:docGrid w:type="linesAndChars" w:linePitch="312" w:charSpace="-2049"/>"""
TABLES = f"""<w:tblStyle w:val="TableGrid"/><w:tblpPr w:leftFromText="180" w:rightFromText="180" w:topFromText="0" w:bottomFromText="160" w:vertAnchor="text"
 w:horzAnchor="margin" w:tblpXSpec="center" w:tblpX="-10" w:tblpY="1" w:tblpYSpec="top"/><w:tblOverlap w:val="never"/><w:tblStyleRowBandSize w:val="1"/>
<w:tblStyleColBandSize w:val="1"/><w:tblW w:w="5000" w:type="pct"/><w:tblW w:w="9360.0" w:type="dxa"/><w:tblW w:w="100%" w:type="pct"/><w:jc w:val="center"/>
<w:tblCellSpacing w:w="15" w:type="dxa"/><w:tblInd w:w="-5" w:type="dxa"/><w:tblBorders><w:top {EDGE}/><w:start {EDGE}/><w:end {EDGE}/><w:insideH {EDGE}/>
<w:insideV {EDGE}/></w:tblBorders><w:tblLayout w:type="fixed"/><w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/><w:start w:w="7" w:type="nil"/>
<w:end w:w="7" w:type="dxa"/></w:tblCellMar><w:tblLook w:val="04A0" w:firstRow="1" w:lastRow="0" w:firstColumn="1" w:lastColumn="0" w:noHBand="0" w:noVBand="1"/>"""
ROWS = """<w:cnfStyle w:val="100000000000" w:firstRow="1" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" w:oddVBand="0" w:evenVBand="0" w:oddHBand="0"
 w:evenHBand="0" w:firstRowFirstColumn="0" w:firstRowLastColumn="0" w:lastRowFirstColumn="0" w:lastRowLastColumn="0"/><w:gridBefore w:val="1"/>
<w:gridAfter w:val="2"/><w:wBefore w:w="113" w:type="dxa"/><w:wAfter w:w="0" w:type="auto"/><w:trHeight w:val="454" w:hRule="exact"/><w:trHeight w:hRule="atLeast" w:val="20"/>"""
CELLS = f"""<w:tcW w:w="4675" w:type="dxa"/><w:gridSpan w:val="2"/><w:hMerge w:val="restart"/><w:vMerge w:val="continue"/><w:vMerge/>
<w:tcBorders><w:tl2br {EDGE}/><w:tr2bl w:val="threeDEmboss" w:sz="6" w:space="0" w:color="auto"/></w:tcBorders><w:textDirection w:val="tbRl"/><w:vAlign w:val="bottom"/>"""
STYLE_PARTS = """<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:link w:val="Heading1Char"/><w:uiPriority w:val="99"/>
<w:tblStylePr w:type="band1Horz"><w:tcPr><w:vAlign w:val="top"/></w:tcPr></w:tblStylePr>"""
LEVELS = """<w:start w:val="1"/><w:numFmt w:val="decimalZero"/><w:lvlRestart w:val="0"/><w:pStyle w:val="Heading1"/><w:suff w:val="nothing"/><w:lvlJc w:val="left"/>"""
LIST = """<w:multiLevelType w:val="hybridMultilevel"/><w:styleLink w:val="Heading1"/><w:numStyleLink w:val="Normal"/>"""
SETTINGS = """<w:defaultTabStop w:val="708"/><w:evenAndOddHeaders w:val="0"/><w:compat>
<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>
<w:compatSetting w:name="overrideTableStyleFontSizeAndJustification" w:uri="http://schemas.microsoft.com/office/word" w:val="1"/></w:compat>"""
STYLE_HEADS = ('<w:style w:type="paragraph" w:default="1" w:styleId="Normal">', '<w:style w:type="character" w:customStyle="0" w:styleId="Heading1Char">')
COLUMNS = '<w:gridCol w:w="2337.5"/><w:gridCol w:w="4675"/>'


def pieces(text: str) -> list[str]:
    """The tags with attributes of a snippet, as the writers write them."""
    return [re.sub(r"\s+", " ", tag) for tag in re.findall(r"<[\w:]+\s[^<>]*>", text)]


def untried(table: dict, snippets: str) -> set[tuple[str, str]]:
    """The attributes of a table with a rule no snippet has a value for; a rule several elements share is tried once."""
    shown = {(m.group(1), a) for m in re.finditer(r"<(?:w:)?(\w+)([^<>]*)>", snippets) for a in re.findall(r"(\w+)=", m.group(2))}
    tried = {(a, table[e][a]) for e, a in shown if a in table.get(e, {})}
    return {(e, a) for e, rules in table.items() for a, fits in rules.items() if (a, fits) not in tried}


def yes_or_no(spec: dict, shown: str) -> str:
    """The elements of an allow-list that only say yes or no, both ways."""
    names = [n for n in spec if WORD.get(n) == WORD["b"] and f"<w:{n} " not in shown]
    return "".join(f'<w:{n}/><w:{n} w:val="0"/>' for n in names)


def ordinary_word_file() -> tuple[bytes, dict[str, str]]:
    p, r = P + yes_or_no(word.PPR, P), CHARACTERS + yes_or_no(word.RPR, CHARACTERS)
    s = SECTIONS + yes_or_no(word.SECTPR, SECTIONS)
    t, row = TABLES + yes_or_no(word.TBLPR, TABLES), ROWS + yes_or_no(word.TRPR, ROWS)
    c, own = CELLS + yes_or_no(word.TCPR, CELLS), STYLE_PARTS + yes_or_no(word.STYLE, STYLE_PARTS)
    lvl = LEVELS + yes_or_no(word.LEVEL, LEVELS)
    text = f"<w:r><w:rPr>{r}</w:rPr><w:t>{TEXT}</w:t></w:r>"
    body = (f"<w:p><w:pPr>{p}</w:pPr>{text}</w:p><w:tbl><w:tblPr>{t}</w:tblPr><w:tblGrid>{COLUMNS}</w:tblGrid><w:tr><w:trPr>{row}</w:trPr>"
            f"<w:tc><w:tcPr>{c}</w:tcPr><w:p>{text}</w:p></w:tc></w:tr></w:tbl><w:sectPr>{s}</w:sectPr>")
    styles = (f'{STYLE_HEADS[0]}<w:name w:val="Normal"/></w:style>{STYLE_HEADS[1]}<w:name w:val="Heading 1 Char"/></w:style>'
              f'<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>{own}</w:style>'
              '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style>')
    lists = (f'<w:abstractNum w:abstractNumId="0">{LIST}<w:lvl w:ilvl="0">{lvl}<w:lvlText w:val="%1."/></w:lvl></w:abstractNum><w:num w:numId="1">'
             '<w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl="8"><w:startOverride w:val="4"/></w:lvlOverride></w:num>')
    data = package(body, styles=story("styles", styles), numbering=story("numbering", lists), settings=story("settings", SETTINGS))
    return data, {"word/document.xml": p + r + s + t + row + c + COLUMNS, "word/styles.xml": styles, "word/numbering.xml": lists,
                  "word/settings.xml": SETTINGS}


def test_d45_ordinary_values_of_a_word_file_are_kept_as_they_were():
    data, given_parts = ordinary_word_file()
    out = parts_of(write_docx_layout(data, *checked(DocxAdapter(), data)))
    lost = [(part, tag) for part, text in given_parts.items() for tag in pieces(text) if tag not in out[part]]
    assert lost == []
    assert untried(WORD, "".join(given_parts.values())) == set()


X_FONT = """<b/><b val="0"/><i val="1"/><strike val="true"/><condense val="0"/><extend val="0"/><outline val="0"/><shadow val="0"/><u/><u val="singleAccounting"/>
<vertAlign val="subscript"/><sz val="9.5"/><color rgb="FF2F5496"/><color theme="1"/><color indexed="64"/><color auto="1"/><color rgb="FF0000" tint="-4.9989318521683403E-2"/>
<name val="Times New Roman"/><family val="2"/><charset val="134"/>"""
X_FILL = """<patternFill patternType="solid"><fgColor rgb="FFE3EEF0"/><bgColor indexed="64"/></patternFill>
<gradientFill degree="90"><stop position="0"><color rgb="FF000000"/></stop><stop position="0.5"><color rgb="FFFFFFFF"/></stop></gradientFill>
<gradientFill type="path" left="0.5" right="0.5" top="0.5" bottom="0.5"><stop position="1"><color rgb="FFFFFFFF"/></stop></gradientFill>"""
X_BORDER = '<border diagonalUp="1" diagonalDown="0" outline="0">' + "".join(
    f'<{side} style="mediumDashDotDot"><color rgb="FF9BB3B8"/></{side}>' for side in excel.BORDER) + "</border>"
X_FORMAT = ('<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" quotePrefix="1" pivotButton="0" applyNumberFormat="1" applyFont="1" '
            'applyFill="1" applyBorder="1" applyAlignment="1" applyProtection="1"><alignment horizontal="centerContinuous" vertical="center" '
            'textRotation="255" wrapText="1" indent="2" relativeIndent="-1" justifyLastLine="0" shrinkToFit="0" readingOrder="1"/>'
            '<protection locked="0" hidden="1"/></xf>')
X_VIEW = ('<sheetView windowProtection="0" showFormulas="0" showGridLines="0" showRowColHeaders="1" showZeros="0" rightToLeft="0" tabSelected="1" '
          'showRuler="1" showOutlineSymbols="1" defaultGridColor="0" showWhiteSpace="0" view="pageLayout" topLeftCell="A1" colorId="64" '
          'zoomScale="85" zoomScaleNormal="100" zoomScaleSheetLayoutView="100" zoomScalePageLayoutView="70" workbookViewId="0">'
          '<pane xSplit="1" ySplit="2.5" topLeftCell="B3" activePane="bottomRight" state="frozen"/>'
          '<selection pane="bottomRight" activeCell="B3" activeCellId="0" sqref="B3 D4:XFD1048576"/></sheetView>')
X_SHEET = ('<tabColor rgb="FF0F4C5C"/><outlinePr applyStyles="0" summaryBelow="0" summaryRight="0" showOutlineSymbols="1"/>'
           '<pageSetUpPr autoPageBreaks="0" fitToPage="1"/>')
X_SIZES = ('<sheetFormatPr baseColWidth="10" defaultColWidth="8.7265625" defaultRowHeight="14.5" customHeight="1" zeroHeight="0" thickTop="0" '
           'thickBottom="1" outlineLevelRow="1" outlineLevelCol="2"/>')
X_COLUMN = '<col min="4" max="16384" width="9.140625" style="1" hidden="0" bestFit="1" customWidth="1" phonetic="0" outlineLevel="2" collapsed="0"/>'
X_ROW = '<row r="1" ht="33.75" customHeight="1" s="1" customFormat="1" outlineLevel="1" collapsed="0">'
X_PAGE = ('<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
          '<pageSetup orientation="landscape" paperSize="9" scale="85" fitToWidth="1" fitToHeight="0"/>')
X_BOOK = '<workbookView activeTab="0" firstSheet="0" tabRatio="600"/>'
X_STYLE = '<cellStyle name="20% - Accent1" xfId="0" builtinId="30"/>'
X_NUMBER = '<numFmt numFmtId="164" formatCode="yyyy\\-mm\\-dd"/>'


def test_d45_ordinary_values_of_a_workbook_are_kept_as_they_were():
    styles = (f'<styleSheet xmlns="{g._XL}"><numFmts>{X_NUMBER}</numFmts><fonts><font>{X_FONT}</font></fonts><fills><fill>{X_FILL}</fill></fills>'
              f"<borders>{X_BORDER}</borders><cellStyleXfs><xf/></cellStyleXfs><cellXfs><xf/>{X_FORMAT}</cellXfs><cellStyles>{X_STYLE}</cellStyles></styleSheet>")
    sheet = (f'<worksheet xmlns="{g._XL}"><sheetPr>{X_SHEET}</sheetPr><sheetViews>{X_VIEW}</sheetViews>{X_SIZES}<cols>{X_COLUMN}</cols><sheetData>'
             f'{X_ROW}<c r="A1" s="1" t="inlineStr"><is><t>{TEXT}</t></is></c></row></sheetData>{X_PAGE}</worksheet>')
    book = (f'<workbook xmlns="{g._XL}" xmlns:r="{R}"><bookViews>{X_BOOK}</bookViews><sheets><sheet name="Labs" sheetId="1" r:id="rId1"/></sheets></workbook>')
    data = g.build_xlsx([("Labs", g._XML + sheet, False)], {"xl/styles.xml": g._XML + styles, "xl/workbook.xml": g._XML + book})
    out = "".join(parts_of(write_xlsx_layout(data, *checked(XlsxAdapter(), data))).values())
    snippets = "".join((X_FONT, X_FILL, X_BORDER, X_FORMAT, X_VIEW, X_SHEET, X_SIZES, X_COLUMN, X_ROW, X_PAGE, X_BOOK, X_STYLE, X_NUMBER, '<c r="A1" s="1" t="inlineStr">'))
    assert [tag for tag in pieces(snippets) if tag not in out] == []
    assert untried(EXCEL, snippets) == set()


@pytest.mark.parametrize("code", [
    "General", "0.00", "#,##0.00_);(#,##0.00)", '"$"#,##0.00_);[Red]\\("$"#,##0.00\\)', '_($* #,##0.00_);_($* \\(#,##0.00\\);_($* "-"??_);_(@_)',
    "_-* #,##0.00\\ [$€-407]_-;\\-* #,##0.00\\ [$€-407]_-", "[$€-2]\\ #,##0.00", "[$USD]\\ #,##0", "#,##0\\ [$kr-41D]", "_-* #,##0.00\\ _D_M_-",
    "mm/dd/yyyy", "yyyymmdd", "d-mmm-yy", "[$-409]d\\-mmm\\-yyyy;@", "[$-F800]dddd\\,\\ mmmm\\ dd\\,\\ yyyy", '[$-F800]dddd", "mmmm\\ dd", "yyyy',
    "h:mm\\ AM/PM", "[h]:mm:ss", "mm:ss.0", "0.0%", '0.0"%"', "0.00E+00", "# ?/8", "# ??/100", "00000\\-0000", "000\\-00\\-0000",
    "[<=9999999]###\\-####;\\(###\\)\\ ###\\-####", '"+1 "\\(000\\)\\ 000\\-0000', "[Color10]0.0;[Red]\\-0.0;0", "[$-411]ge\\.m\\.d", "yyyy年m月d日", "@", "0;;;@"])
def test_d45_ordinary_number_formats_are_kept(code):
    assert number_format(code)


@pytest.mark.parametrize("code", [
    "Maria Gonzalez", "4482913", '"Patient "@', '0"4482913"', "0\\4\\4\\8\\2", "\\M\\a\\r\\i\\a", "_M_a_r_i_a", "[$Maria-409]0", "[$Liu]0", "[$4482913]0",
    "[<4482913]0;0", "[=4482913]0", "0;Gonzalez", "[Gonzalez]0", "[$-4482913]0", "0*4 482913", "0" * 121, '"open'])
def test_sec11_a_number_format_with_words_or_a_number_of_its_own_is_not_kept(code):
    assert not number_format(code)


# -- what refers to something else ---------------------------------------------------------------------------------
def test_sec11_lists_and_notes_are_counted_anew_and_everything_still_refers_to_them():
    note = '<w:footnote w:id="{}"{}><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:footnote>'
    notes = note.format("7", ' w:type="separator"', "") + note.format("8", ' w:type="continuationSeparator"', "") \
        + note.format("4482913", "", "Seen by the nurse.") + note.format("5531208", "", "Labs in 8 weeks.")
    abstract = '<w:abstractNum w:abstractNumId="{}"><w:lvl w:ilvl="0"><w:numFmt w:val="{}"/></w:lvl></w:abstractNum>'
    lists = (abstract.format("5531208", "decimal") + abstract.format("4482913", "upperRoman")
             + '<w:num w:numId="4482913"><w:abstractNumId w:val="4482913"/></w:num><w:num w:numId="5531208"><w:abstractNumId w:val="5531208"/></w:num>')
    item = '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{}"/></w:numPr></w:pPr><w:r><w:t>Rest</w:t></w:r></w:p>'
    body = ('<w:p><w:r><w:t>Stable</w:t></w:r><w:r><w:footnoteReference w:id="5531208"/></w:r><w:r><w:footnoteReference w:id="4482913"/></w:r></w:p>'
            + item.format("4482913") + item.format("5531208") + item.format("0") + item.format("99"))
    data = package(body, footnotes=story("footnotes", notes), numbering=story("numbering", lists))
    out = parts_of(write_docx_layout(data, *checked(DocxAdapter(), data)))
    assert re.findall(r'footnoteReference w:id="(-?\d+)"', out["word/document.xml"]) == ["2", "1"]
    assert re.findall(r'<w:footnote w:id="(-?\d+)"', out["word/footnotes.xml"]) == ["-1", "0", "1", "2"]
    assert re.search(r'w:id="1">.*nurse.*w:id="2">.*8 weeks', out["word/footnotes.xml"])
    assert re.findall(r'<w:numId w:val="(\d+)"/>', out["word/document.xml"]) == ["1", "2", "0", "0"]    # nobody defines 99: no list
    assert re.findall(r'<w:num w:numId="(\d+)"><w:abstractNumId w:val="(\d+)"/>', out["word/numbering.xml"]) == [("1", "1"), ("2", "0")]
    assert "4482913" not in "".join(out.values()) and "5531208" not in "".join(out.values())


def test_sec11_the_number_formats_of_a_workbook_are_counted_anew():
    styles = (f'<styleSheet xmlns="{g._XL}"><numFmts><numFmt numFmtId="4482913" formatCode="0.000"/><numFmt numFmtId="170" formatCode="0.0"/></numFmts>'
              '<cellXfs><xf numFmtId="4482913"/><xf numFmtId="170"/><xf numFmtId="165"/><xf numFmtId="14"/></cellXfs></styleSheet>')
    cells = [g._xl_cell(f"{col}1", 1.5, style=n) for n, col in enumerate("ABC")] + ['<c r="D1" s="4482913"/>']
    data = g.build_xlsx([("Sheet1", g._xl_sheet([(1, cells, False)]), False)], {"xl/styles.xml": g._XML + styles})
    out = parts_of(write_xlsx_layout(data, *checked(XlsxAdapter(), data)))
    assert '<numFmt numFmtId="164" formatCode="0.000"/><numFmt numFmtId="165" formatCode="0.0"/>' in out["xl/styles.xml"]
    assert re.search(r'<cellXfs count="4"><xf numFmtId="164"/><xf numFmtId="165"/><xf/><xf numFmtId="14"/></cellXfs>', out["xl/styles.xml"])
    assert '<c r="D1"/>' in out["xl/worksheets/sheet1.xml"]


def test_sec11_an_element_without_the_value_it_needs_is_left_out_not_turned_on():
    """`<w:b/>` without its value would mean bold, a page without its size any size."""
    body = ('<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="Gonzalez"/></w:tabs></w:pPr><w:r><w:rPr><w:b w:val="Gonzalez"/><w:i/></w:rPr>'
            f'<w:t>{TEXT}</w:t></w:r></w:p><w:sectPr><w:pgSz w:w="Gonzalez" w:h="15840"/><w:cols w:num="2" w:sep="Gonzalez"/></w:sectPr>')
    data = package(body)
    out = parts_of(write_docx_layout(data, *checked(DocxAdapter(), data)))["word/document.xml"]
    assert "<w:b" not in out.replace("<w:body>", "") and "<w:i/>" in out and "pgSz" not in out and "<w:tabs" not in out
    assert '<w:cols w:num="2"/>' in out


@pytest.mark.parametrize("name", ["Normal 4482913", "Heading 44 82 91 3", "44 82 91 3", "Normal 李明", "Gonzalez"])
def test_sec11_a_style_name_with_a_number_or_a_word_of_its_own_is_not_kept(name):
    from documents._names import builtin_style_name

    assert not builtin_style_name(name) and not excel._excel_style_name(name)


def test_sec11_a_list_label_is_numbers_and_signs_or_one_bullet():
    kept = ["%1.", "%1.%2.%3.", "(%1)", "•", "o", "\uf0b7", "-", "", " \uf0a7 "]
    assert [t for t in kept if not word._LIST_LABEL.fullmatch(t)] == []
    in_symbols = "".join(chr(0xF000 + ord(ch)) for ch in "GONZALEZ")          # readable in a sign font
    assert [t for t in ("Gonzalez %1", "4482913", in_symbols, "oo", "%1o") if word._LIST_LABEL.fullmatch(t)] == []


@pytest.mark.parametrize("ref", ["A4482913", "ZZZ1", "GONZALEZ1", "A0", "A1\n"])
def test_sec11_a_cell_no_sheet_has_is_refused_when_the_file_is_read(ref):
    data = g.build_xlsx([("Sheet1", g._xl_sheet([(1, [g._xl_cell("A1", TEXT), f'<c r="{ref.strip() if ref != "A1\n" else "A1&#10;"}"/>'], False)]), False)])
    assert XlsxAdapter().read(data, "job-v").unsupported


# -- the writers that take no attributes: PDF -----------------------------------------------------------------------
def test_sec11_no_name_or_property_of_a_pdf_reaches_its_downloads():
    """The names inside a PDF (fonts, layers, languages, structure, properties) are free text as well."""
    c = "GONZALEZ4482913"
    pdf = g.PdfBuilder()
    pdf.objects[pdf.font - 1] = (
        f"<< /Type /Font /Subtype /Type1 /Name /{c} /BaseFont /{c} /Encoding /WinAnsiEncoding /FirstChar 32 /LastChar 126 "
        f"/Widths [{' '.join(['556'] * 95)}] /FontDescriptor << /Type /FontDescriptor /FontName /{c} /FontFamily ({c}) /Flags 32 "
        "/FontBBox [0 0 1 1] /ItalicAngle 0 /Ascent 700 /Descent -200 /CapHeight 700 /StemV 80 >> >>").encode()
    page = pdf.page(f"/Span << /ActualText ({c}) /Alt ({c}) /Lang ({c}) /MCID 0 >> BDC {g.text_stream([TEXT])} EMC /OC /{c} BDC 0 0 m 9 9 l S EMC")
    layer = f"/Properties << /{c} << /Type /OCG /Name ({c}) >> >> /XObject <<"
    pdf.objects[page - 1] = (pdf.objects[page - 1].replace(b"/XObject <<", layer.encode())
                             .replace(b"/Type /Page ", f"/Type /Page /PieceInfo << /{c} << /Private ({c}) >> >> /Lang ({c}) ".encode()))
    pdf.catalog_extra = f"/Lang ({c}) /PageLabels << /Nums [0 << /P ({c}) >>] >> /StructTreeRoot << /Type /StructTreeRoot /RoleMap << /{c} /P >> >>"
    pdf.info = " ".join(f"/{key} ({c})" for key in ("Title", "Author", "Subject", "Keywords", "Creator", "Producer", c))
    pdf.trailer_extra = f" /ID [({c}) ({c})]"
    data = pdf.build()
    doc, result = checked(PdfAdapter(), data)
    for out in (write_pdf_layout(data, doc, result, []), DocumentWriter().write(doc, result, "pdf", source=data)):
        streams = [zlib.decompress(s) for s in re.findall(rb"/FlateDecode[^>]*>>\s*stream\r?\n(.*?)\r?\nendstream", out, re.DOTALL)]
        for text in (out.decode("latin-1"), out.decode("utf-16-be", "ignore"), *(s.decode("latin-1") for s in streams)):
            assert not any(needle in text for needle in NEEDLES)
