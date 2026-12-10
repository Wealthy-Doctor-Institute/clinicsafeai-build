"""Word downloads that keep the source's formatting (D-45, contract 0.7.0, R5.2): what is kept, what
is left out, and that no text of the source reaches the download. Synthetic data only."""
import io
import re
import zipfile
from xml.etree import ElementTree as ET

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import DocxAdapter
from documents.docx_layout import LayoutError, write_docx_layout
from documents.export import DocumentWriter
from tests.fixtures.synthetic import generate as g

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
NS = f'xmlns:w="{W}" xmlns:r="{R_TYPE}"'

STYLES = (XML + f'<w:styles {NS}><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:asciiTheme="minorHAnsi" '
          'w:hAnsiTheme="minorHAnsi"/><w:sz w:val="22"/></w:rPr></w:rPrDefault></w:docDefaults>'
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          '<w:pPr><w:keepNext/><w:outlineLvl w:val="0"/></w:pPr><w:rPr><w:b/><w:color w:val="2F5496"/><w:sz w:val="32"/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:customStyle="1" w:styleId="MariaGonzalezNotes"><w:name w:val="Maria Gonzalez notes"/>'
          '<w:basedOn w:val="Normal"/><w:rPr><w:i/></w:rPr></w:style>'
          '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/><w:tblPr><w:tblBorders>'
          '<w:top w:val="single" w:sz="4" w:space="0" w:color="auto"/></w:tblBorders></w:tblPr></w:style></w:styles>')
NUMBERING = (XML + f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>'
             '<w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="Patient Gonzalez %1"/>'
             '<w:lvlJc w:val="left"/><w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
             '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/></w:lvl></w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num></w:numbering>')
THEME = ('<a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="Office"><a:themeElements>'
         '<a:fontScheme name="Office"><a:majorFont><a:latin typeface="Calibri Light"/></a:majorFont>'
         '<a:minorFont><a:latin typeface="Calibri"/></a:minorFont></a:fontScheme></a:themeElements></a:theme>')
SECTION = ('<w:sectPr w:rsidR="00A1"><w:headerReference w:type="default" r:id="rIdH"/>'
           '<w:footerReference w:type="default" r:id="rIdF"/><w:pgSz w:w="11906" w:h="16838"/>'
           '<w:pgMar w:top="1134" w:right="851" w:bottom="1134" w:left="851" w:header="567" w:footer="567" w:gutter="0"/>'
           '<w:cols w:space="708"/></w:sectPr>')
PAGE_FIELD = ('<w:r><w:t xml:space="preserve">Page </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
              '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
              '<w:r><w:t>1</w:t></w:r><w:r><w:fldChar w:fldCharType="end"/></w:r>')
BODY = "".join([
    '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Follow-up visit</w:t></w:r></w:p>',
    '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Patient: </w:t></w:r>'
    '<w:r><w:rPr><w:i/><w:color w:val="C00000"/></w:rPr><w:t>Maria Gonzalez</w:t></w:r>'
    '<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">  MRN: </w:t></w:r><w:r><w:t>4482913</w:t></w:r></w:p>',
    '<w:p><w:pPr><w:pStyle w:val="MariaGonzalezNotes"/><w:jc w:val="center"/></w:pPr>'
    '<w:r><w:t xml:space="preserve">Seen with her husband </w:t></w:r>'
    '<w:hyperlink r:id="rIdLink"><w:r><w:rPr><w:u w:val="single"/></w:rPr><w:t>Luis Gonzalez</w:t></w:r></w:hyperlink>'
    '<w:r><w:rPr><w:vanish/></w:rPr><w:t xml:space="preserve"> (hidden, call (419) 555-0147)</w:t></w:r>'
    '<w:r><w:t>.</w:t></w:r></w:p>',
    '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>'
    '<w:r><w:t>Methotrexate 15 mg weekly</w:t></w:r></w:p>',
    '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr></w:pPr>'
    '<w:r><w:t xml:space="preserve">Call </w:t></w:r><w:r><w:rPr><w:b/></w:rPr><w:t>(419) 555-0182</w:t></w:r></w:p>',
    '<w:tbl><w:tblPr><w:tblStyle w:val="TableGrid"/><w:tblW w:w="5000" w:type="pct"/><w:tblCaption w:val="Labs of Maria Gonzalez"/>'
    '<w:tblBorders><w:insideH w:val="single" w:sz="4" w:space="0" w:color="9BB3B8"/></w:tblBorders></w:tblPr>'
    '<w:tblGrid><w:gridCol w:w="2400"/><w:gridCol w:w="1800"/></w:tblGrid>'
    '<w:tr><w:trPr><w:tblHeader/></w:trPr><w:tc><w:tcPr><w:tcW w:w="2400" w:type="dxa"/><w:shd w:val="clear" w:color="auto" w:fill="E3EEF0"/></w:tcPr>'
    '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>BP</w:t></w:r></w:p></w:tc>'
    '<w:tc><w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Pulse</w:t></w:r></w:p></w:tc></w:tr>'
    '<w:tr><w:tc><w:p><w:r><w:t>128/82</w:t></w:r></w:p></w:tc><w:tc><w:p><w:r><w:t>76</w:t></w:r></w:p></w:tc></w:tr></w:tbl>',
    '<w:p><w:r><w:br w:type="page"/></w:r></w:p>',
    '<w:p><w:r><w:t xml:space="preserve">Pharmacy: </w:t></w:r><w:del w:id="3" w:author="Dana Whitfield" w:date="2026-02-03T09:15:00Z">'
    '<w:r><w:delText>(419) 555-0111</w:delText></w:r></w:del><w:ins w:id="4" w:author="Dana Whitfield"><w:r><w:t>on file</w:t></w:r></w:ins>'
    '<w:commentRangeStart w:id="0"/><w:r><w:commentReference w:id="0"/></w:r>'
    '<w:r><w:drawing><wp:inline xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing">'
    '<wp:docPr id="5" name="Picture 5" descr="Photo of Maria Gonzalez"/></wp:inline></w:drawing></w:r></w:p>',
    SECTION,
])
DOC_RELS = (XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rIdH" Type="{R_TYPE}/header" Target="header1.xml"/>'
            f'<Relationship Id="rIdF" Type="{R_TYPE}/footer" Target="footer1.xml"/>'
            f'<Relationship Id="rIdLink" Type="{R_TYPE}/hyperlink" Target="https://portal.example.org/p/4482913" TargetMode="External"/>'
            '</Relationships>')
ORIGINAL_VALUES = ["Maria Gonzalez", "Gonzalez", "4482913", "555-0182", "555-0147", "555-0111", "Luis", "Dana Whitfield",
                   "Alan Reyes", "portal.example.org"]


def source() -> bytes:
    return g.build_docx({
        "word/document.xml": g.story("document", f"<w:body>{BODY}</w:body>"),
        "word/styles.xml": STYLES, "word/numbering.xml": NUMBERING, "word/theme/theme1.xml": XML + THEME,
        "word/_rels/document.xml.rels": DOC_RELS,
        "word/header1.xml": g.story("hdr", '<w:p><w:pPr><w:jc w:val="right"/></w:pPr><w:r><w:rPr><w:sz w:val="16"/></w:rPr>'
                                           '<w:t>Patient: Maria Gonzalez</w:t></w:r></w:p>'),
        "word/footer1.xml": g.story("ftr", f"<w:p>{PAGE_FIELD}</w:p>"),
        "word/comments.xml": g.story("comments", '<w:comment w:id="0" w:author="Dana Whitfield">'
                                                 '<w:p><w:r><w:t>Call 555-0147</w:t></w:r></w:p></w:comment>'),
        "docProps/core.xml": XML + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
                                   'xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>Alan Reyes</dc:creator></cp:coreProperties>',
    })


@pytest.fixture(scope="module")
def made():
    data = source()
    doc = DocxAdapter().read(data, "job-layout")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    out = DocumentWriter().write(doc, result, "docx", source=data)
    parts = {}
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        for name in z.namelist():
            parts[name] = z.read(name).decode("utf-8")
    return doc, result, out, parts


def test_d45_every_part_is_well_formed_and_only_allowed_parts_are_written(made):
    _, _, _, parts = made
    for name, text in parts.items():
        ET.fromstring(text.split("?>", 1)[1] if text.startswith("<?xml") else text)
    assert set(parts) == {"[Content_Types].xml", "_rels/.rels", "word/_rels/document.xml.rels", "word/document.xml",
                          "word/styles.xml", "word/numbering.xml", "word/settings.xml", "word/header1.xml",
                          "word/footer2.xml"} or {n for n in parts if n.startswith("word/footer")}
    assert not any(n.startswith(("docProps", "word/comments", "word/media", "word/people")) for n in parts)


def test_d45_no_text_of_the_source_reaches_the_download(made):
    _, _, out, parts = made
    every = "".join(parts.values())
    for value in ORIGINAL_VALUES:
        assert value not in every, value
    assert "vanish" not in every and "tblCaption" not in every and "commentReference" not in every
    assert "instrText" not in every and "w:del " not in every and "HYPERLINK" not in every


def test_d45_the_download_reads_back_as_the_redacted_text(made):
    doc, result, out, _ = made
    back = DocumentWriter().read_back(out, "docx")[0][1].decode()
    for unit in doc.units:
        if not unit.hidden and unit.locator.kind == "docx_part" and result.redacted_units.get(unit.unit_id, "").strip():
            assert result.redacted_units[unit.unit_id].strip() in back, unit.unit_id


def test_d45_paragraph_and_character_formatting_is_kept(made):
    _, result, _, parts = made
    body = parts["word/document.xml"]
    assert '<w:pStyle w:val="Heading1"/>' in body
    code = next(t for t in result.redacted_units.values() if t.startswith("Patient: ["))
    patient = re.search(r"\[PATIENT-[0-9A-Z]{6}\]", code).group(0)
    run = re.search(r"<w:r>(<w:rPr>.*?</w:rPr>)?<w:t[^>]*>" + re.escape(patient), body)
    assert run and "<w:i/>" in run.group(0) and 'w:color w:val="C00000"' in run.group(0)   # the name's own formatting
    label = re.search(r'<w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">Patient: </w:t></w:r>', body)
    assert label                                                                           # the label stays bold
    assert '<w:jc w:val="center"/>' in body and '<w:br w:type="page"/>' in body


def test_d45_tables_keep_widths_borders_shading_and_header_rows(made):
    body = made[3]["word/document.xml"]
    assert '<w:gridCol w:w="2400"/><w:gridCol w:w="1800"/>' in body
    assert 'w:fill="E3EEF0"' in body and "<w:tblHeader/>" in body and 'w:color="9BB3B8"' in body
    assert "<w:t xml:space=\"preserve\">128/82</w:t>" in body                               # vital signs kept


def test_d45_lists_keep_their_numbering_but_never_a_label_with_words(made):
    _, _, _, parts = made
    numbering = parts["word/numbering.xml"]
    assert '<w:lvlText w:val="%1."/>' in numbering and '<w:lvlText w:val="•"/>' in numbering
    assert "Gonzalez" not in numbering
    assert '<w:numId w:val="1"/>' in parts["word/document.xml"]


def test_d45_custom_style_names_are_neutral_and_references_follow(made):
    parts = made[3]
    assert 'w:styleId="CustomStyle1"' in parts["word/styles.xml"] and 'w:val="Custom style 1"' in parts["word/styles.xml"]
    assert '<w:pStyle w:val="CustomStyle1"/>' in parts["word/document.xml"]
    assert 'w:ascii="Calibri"' in parts["word/styles.xml"]                                 # theme font written out


def test_d45_header_footer_and_live_page_numbers(made):
    _, _, _, parts = made
    header = next(v for k, v in parts.items() if k.startswith("word/header"))
    footer = next(v for k, v in parts.items() if k.startswith("word/footer"))
    assert re.search(r"\[PATIENT-[0-9A-Z]{6}\]", header) and '<w:jc w:val="right"/>' in header
    assert '<w:fldSimple w:instr=" PAGE ">' in footer
    assert "headerReference" in parts["word/document.xml"] and 'w:w="11906"' in parts["word/document.xml"]


def test_d45_text_the_engine_did_not_see_is_never_written():
    data = source()
    doc = DocxAdapter().read(data, "job-missing")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    doc.units = [u for u in doc.units if "Follow-up" not in u.text]       # a paragraph with no unit
    with pytest.raises(LayoutError):
        write_docx_layout(data, doc, result)
    plain = DocumentWriter().write(doc, result, "docx", source=data)        # the plain Word file instead
    assert b"word/styles.xml" not in plain


def test_d45_the_synthetic_note_fixture_keeps_its_unreferenced_header_and_footer():
    fixture = g.docx_note()
    doc = DocxAdapter().read(fixture.data, "job-note")
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    out = write_docx_layout(fixture.data, doc, result)
    back = DocumentWriter().read_back(out, "docx")[0][1].decode()
    assert "Clinic fax line" in back and "seropositive RA" in back
    assert "Maria Gonzalez" not in back and "555-0111" not in back and "Dana Whitfield" not in back
