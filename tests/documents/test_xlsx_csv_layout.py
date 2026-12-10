"""Workbook and CSV downloads that keep the source's layout (D-45, contract 0.7.0, R5.2): what is
kept, what is left out, and that no text of the source reaches the download. Synthetic data only."""
import io
import zipfile
from xml.etree import ElementTree as ET

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import CsvAdapter, XlsxAdapter
from documents.export import DocumentWriter, csv_dialect

XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"


def cell(ref, value, style=None, kind=None, formula=None):
    s = f' s="{style}"' if style is not None else ""
    if kind == "str":
        return f'<c r="{ref}"{s} t="inlineStr"><is><t>{value}</t></is></c>'
    f = f"<f>{formula}</f>" if formula else ""
    return f'<c r="{ref}"{s}>{f}<v>{value}</v></c>'


SHEET1 = (XML + f'<worksheet xmlns="{MAIN}" xmlns:r="{REL}"><sheetPr><tabColor rgb="FF0F4C5C"/></sheetPr>'
          '<sheetViews><sheetView tabSelected="1" workbookViewId="0"><pane ySplit="2" topLeftCell="A3" activePane="bottomLeft" '
          'state="frozen"/></sheetView></sheetViews><sheetFormatPr defaultRowHeight="15"/>'
          '<cols><col min="1" max="1" width="18" customWidth="1"/><col min="2" max="2" width="9" customWidth="1"/>'
          '<col min="3" max="4" width="12" customWidth="1"/></cols><sheetData>'
          f'<row r="1">{cell("A1", "Lab results - Lakeview", 3, "str")}</row>'
          f'<row r="2" ht="20" customHeight="1">{cell("A2", "Patient name", 1, "str")}{cell("B2", "MRN", 1, "str")}'
          f'{cell("C2", "Date of birth", 1, "str")}{cell("D2", "Result", 1, "str")}</row>'
          f'<row r="3">{cell("A3", "Maria Gonzalez", None, "str")}{cell("B3", "4482913", 0, "str")}{cell("C3", "22354", 2)}'
          f'{cell("D3", "18.5", 4, None, "ROUND(18.47,1)")}<c r="E3" s="1"/></row>'
          f'<row r="4">{cell("A4", "Daniel Okafor", None, "str")}{cell("B4", "5531208", 0, "str")}{cell("C4", "21368", 2)}'
          f'{cell("D4", "7.4", 4)}</row></sheetData>'
          '<mergeCells count="1"><mergeCell ref="A1:D1"/></mergeCells>'
          '<conditionalFormatting sqref="D3:D4"><cfRule type="cellIs" dxfId="0" priority="1" operator="equal">'
          '<formula>"Maria Gonzalez"</formula></cfRule></conditionalFormatting>'
          '<dataValidations count="1"><dataValidation type="list" sqref="A3"><formula1>"Maria Gonzalez,Grace Liu"</formula1>'
          '</dataValidation></dataValidations><hyperlinks><hyperlink ref="A3" r:id="rIdL" display="Maria chart"/></hyperlinks>'
          '<pageMargins left="0.5" right="0.5" top="0.75" bottom="0.75" header="0.3" footer="0.3"/>'
          '<pageSetup orientation="landscape" r:id="rIdP"/>'
          '<headerFooter><oddHeader>Maria Gonzalez labs</oddHeader></headerFooter></worksheet>')
SHEET2 = (XML + f'<worksheet xmlns="{MAIN}"><sheetData><row r="1">{cell("A1", "Phone", None, "str")}</row>'
          f'<row r="2">{cell("A2", "(419) 555-0182", None, "str")}</row></sheetData></worksheet>')
STYLES = (XML + f'<styleSheet xmlns="{MAIN}"><numFmts count="2"><numFmt numFmtId="164" formatCode="mm/dd/yyyy"/>'
          '<numFmt numFmtId="165" formatCode="&quot;Patient &quot;@"/></numFmts>'
          '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><scheme val="minor"/></font>'
          '<font><b/><sz val="11"/><color theme="0"/><name val="Calibri"/></font></fonts>'
          '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
          '<fill><patternFill patternType="solid"><fgColor theme="4" tint="-0.249977111117893"/><bgColor indexed="64"/></patternFill></fill></fills>'
          '<borders count="2"><border/><border><left style="thin"><color rgb="FF9BB3B8"/></left><bottom style="thin"><color rgb="FF9BB3B8"/></bottom></border></borders>'
          '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="5"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1"><alignment horizontal="center"/></xf>'
          '<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
          '<xf numFmtId="2" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1"/></cellXfs>'
          '<cellStyles count="2"><cellStyle name="Normal" xfId="0" builtinId="0"/><cellStyle name="Gonzalez style" xfId="0"/></cellStyles>'
          '</styleSheet>')
THEME = ('<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"><a:themeElements><a:clrScheme name="x">'
         '<a:dk1><a:sysClr val="windowText" lastClr="000000"/></a:dk1><a:lt1><a:sysClr val="window" lastClr="FFFFFF"/></a:lt1>'
         '<a:dk2><a:srgbClr val="44546A"/></a:dk2><a:lt2><a:srgbClr val="E7E6E6"/></a:lt2><a:accent1><a:srgbClr val="4472C4"/></a:accent1>'
         '</a:clrScheme></a:themeElements></a:theme>')


def workbook() -> bytes:
    parts = {
        "[Content_Types].xml": XML + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{CT}.sheet.main+xml"/></Types>',
        "_rels/.rels": XML + f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": XML + f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets><sheet name="Gonzalez labs" sheetId="1" r:id="rId1"/>'
        '<sheet name="Contacts" sheetId="2" state="hidden" r:id="rId2"/></sheets><definedNames>'
        '<definedName name="PatientName">\'Gonzalez labs\'!$A$3</definedName></definedNames></workbook>',
        "xl/_rels/workbook.xml.rels": XML + f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/>'
        f'<Relationship Id="rId2" Type="{REL}/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="rId3" Type="{REL}/styles" Target="styles.xml"/>'
        f'<Relationship Id="rId4" Type="{REL}/theme" Target="theme/theme1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": SHEET1, "xl/worksheets/sheet2.xml": SHEET2, "xl/styles.xml": STYLES,
        "xl/theme/theme1.xml": XML + THEME,
        "xl/worksheets/_rels/sheet1.xml.rels": XML + f'<Relationships xmlns="{PKG}"><Relationship Id="rIdL" Type="{REL}/hyperlink" '
        'Target="https://portal.example.org/p/4482913" TargetMode="External"/></Relationships>',
        "xl/comments1.xml": XML + f'<comments xmlns="{MAIN}"><authors><author>Dana Whitfield</author></authors><commentList>'
        '<comment ref="A3" authorId="0"><text><t>Call 555-0147</t></text></comment></commentList></comments>',
        "docProps/core.xml": XML + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Alan Reyes</dc:creator></cp:coreProperties>',
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, text in parts.items():
            z.writestr(name, text)
    return out.getvalue()


@pytest.fixture(scope="module")
def made():
    data = workbook()
    doc = XlsxAdapter().read(data, "job-xl")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    out = DocumentWriter().write(doc, result, "xlsx", source=data)
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        parts = {n: z.read(n).decode() for n in z.namelist()}
    return doc, result, out, parts, engine


def test_d45_only_allowed_parts_and_well_formed_xml(made):
    parts = made[3]
    for text in parts.values():
        ET.fromstring(text.split("?>", 1)[1])
    assert set(parts) == {"[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels",
                          "xl/styles.xml", "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"}


def test_d45_no_text_of_the_source_reaches_the_workbook(made):
    every = "".join(made[3].values())
    for value in ("Maria Gonzalez", "Gonzalez", "4482913", "5531208", "555-0182", "555-0147", "Dana Whitfield",
                  "Alan Reyes", "portal.example.org", "Daniel Okafor", "Patient &quot;", '"Patient '):
        assert value not in every, value
    for left_out in ("<f>", "conditionalFormatting", "dataValidation", "hyperlink", "headerFooter", "definedName",
                     'state="hidden"', "Gonzalez style"):
        assert left_out not in every, left_out


def test_d45_cells_keep_their_places_styles_widths_merges_and_panes(made):
    parts = made[3]
    sheet = parts["xl/worksheets/sheet1.xml"]
    assert '<mergeCell ref="A1:D1"/>' in sheet and 'state="frozen"' in sheet and 'ySplit="2"' in sheet
    assert '<row r="2" ht="20" customHeight="1">' in sheet and '<c r="E3" s="1"/>' in sheet
    assert '<c r="D3" s="4"><v>18.5</v></c>' in sheet                            # the shown value, not the formula
    assert 'width="9"' not in sheet                                               # widened for the MRN code
    assert 'orientation="landscape"' in sheet and 'tabColor rgb="FF0F4C5C"' in sheet
    styles = parts["xl/styles.xml"]
    assert "<b/>" in styles and 'formatCode="mm/dd/yyyy"' in styles and 'formatCode="General"' in styles
    assert 'rgb="FFFFFFFF"' in styles                                             # theme colour written out
    assert 'theme=' not in styles
    assert 'name="Sheet1"' in parts["xl/workbook.xml"] and "Gonzalez" not in parts["xl/workbook.xml"]


def test_d45_dates_cut_to_the_year_are_text_so_the_date_format_cannot_misshow_them(made):
    sheet = made[3]["xl/worksheets/sheet1.xml"]
    assert '<c r="C3" s="2" t="inlineStr"><is><t xml:space="preserve">1961</t></is></c>' in sheet


def test_d45_the_workbook_reads_back_and_passes_the_re_scan(made):
    _, result, out, _, engine = made
    for table, text in DocumentWriter().read_back(out, "xlsx"):
        assert engine.rescan_export(text, result, table=table) == []


# -- CSV ----------------------------------------------------------------------------------------------
SEMI = ('﻿"Patient name";"MRN";"Result"\r\n"Maria Gonzalez";"4482913";"18"\r\n"Daniel Okafor";"5531208";"7,4"\r\n').encode("utf-8")


def test_d45_a_csv_download_keeps_delimiter_line_ending_quoting_and_mark():
    assert csv_dialect(SEMI) == (";", "\r\n", True, True)
    doc = CsvAdapter().read(SEMI, "job-csv")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    out = DocumentWriter().write(doc, result, "csv", source=SEMI)
    assert out.startswith(b"\xef\xbb\xbf") and b'";"' in out and b"\r\n" in out
    text = out.decode("utf-8-sig")
    assert "Maria Gonzalez" not in text and text.splitlines()[0] == '"Patient name";"MRN";"Result"'
    back = DocumentWriter().read_back(out, "csv")[0][1]
    assert back.splitlines()[0] == b"Patient name,MRN,Result"
    assert engine.rescan_export(back, result) == []


def test_d45_a_plain_csv_stays_plain():
    data = b"name,mrn\nMaria Gonzalez,4482913\n"
    assert csv_dialect(data) == (",", "\n", False, False)
    doc = CsvAdapter().read(data, "job-csv2")
    result = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=()).process_document(doc)
    out = DocumentWriter().write(doc, result, "csv", source=data)
    assert out.startswith(b"name,mrn\n") and not out.startswith(b"\xef\xbb\xbf")
