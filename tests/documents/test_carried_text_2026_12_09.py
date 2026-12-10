"""Text a download must never carry (R5.2, R5.4, SEC-11; CLAUDE.md invariant 9), found by the hidden-place
probe of 2026-12-09: a JPEG's comment segment came along with every picture and PDF download of it, and a
Word download kept style names, style ids and font names, which are free text the re-scan never reads.
Synthetic data only."""
import io
import zipfile

import pytest
from PIL import Image, ImageCms

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import DocxAdapter, ImageAdapter, PageDownloadWriter, ocr
from documents.docx_layout import write_docx_layout
from tests.fixtures.synthetic import generate as g

CANARY = "Varn Qxbokuzi"           # an invented person: none of it may reach a download


def checked(adapter, data, name="job-c"):
    doc = adapter.read(data, name)
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    result = engine.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = engine.apply_decision(result, f.finding_id, "remove")
    return doc, result


def every_text(data: bytes) -> str:
    """The bytes as text in three encodings, and every part of a package unpacked."""
    out = [data.decode("latin-1"), data.decode("utf-16-le", "ignore")]
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            out += [package.read(n).decode("utf-8", "ignore") + n for n in package.namelist()]
    return "\n".join(out)


# -- pictures: nothing but the pixels -----------------------------------------------------------------
def photo_with_text_everywhere() -> bytes:
    picture = g.text_picture(["Assessment: seropositive RA", "methotrexate 15 mg weekly"]).convert("RGB")
    exif = Image.Exif()
    exif[0x013B] = CANARY                                       # Artist
    exif[0x010E] = "Patient " + CANARY                          # ImageDescription
    xmp = (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           f'<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator>{CANARY}</dc:creator>'
           "</rdf:Description></rdf:RDF></x:xmpmeta>").encode()
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    profile = profile.replace(b"sRGB", CANARY.encode()[:4]) + CANARY.encode()   # free text in the colour profile
    buffer = io.BytesIO()
    picture.save(buffer, "JPEG", exif=exif.tobytes(), comment=("Patient " + CANARY).encode(), xmp=xmp,
                 icc_profile=profile)
    return buffer.getvalue()


@pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
@pytest.mark.parametrize("fmt", ["jpg", "png", "tiff", "pdf"])
def test_sec11_a_picture_download_carries_no_comment_xmp_exif_or_profile_text(fmt):
    data = photo_with_text_everywhere()
    doc, result = checked(ImageAdapter(), data)
    out = PageDownloadWriter().write(data, doc, result, [], fmt)
    assert CANARY not in every_text(out) and "Qxbokuzi" not in every_text(out)
    if fmt != "pdf":
        picture = Image.open(io.BytesIO(out))
        assert not {"comment", "xmp", "exif", "icc_profile"} & set(picture.info), picture.info.keys()


@pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
def test_sec11_every_frame_read_from_a_picture_file_is_pixels_only():
    from documents import pages
    frames = list(pages.picture_frames(pages.open_picture(photo_with_text_everywhere())))
    assert frames and all(not frame.info for frame in frames)


# -- Word: names that are free text ------------------------------------------------------------------
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS = f'xmlns:w="{W}" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
STYLES = (g._XML + f"<w:styles {NS}>"
          '<w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Varn Qxbokuzi Sans" w:hAnsi="Calibri"/></w:rPr>'
          "</w:rPrDefault></w:docDefaults>"
          '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
          '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
          '<w:rPr><w:b/></w:rPr></w:style>'
          '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/></w:style>'
          '<w:style w:type="character" w:styleId="Heading1Char"><w:name w:val="Heading 1 Char"/></w:style>'
          '<w:style w:type="table" w:styleId="TableGrid"><w:name w:val="Table Grid"/></w:style>'
          # not marked as custom, yet named for a person: a template from another program
          '<w:style w:type="paragraph" w:styleId="VarnQxbokuziLetter"><w:name w:val="Varn Qxbokuzi letter"/>'
          '<w:basedOn w:val="Normal"/><w:rPr><w:i/></w:rPr></w:style>'
          '<w:style w:type="character" w:styleId="Qxbokuzi"><w:name w:val="Strong Note"/></w:style>'
          "</w:styles>")
BODY = ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Follow-up visit</w:t></w:r></w:p>'
        '<w:p><w:pPr><w:pStyle w:val="VarnQxbokuziLetter"/></w:pPr><w:r><w:rPr><w:rStyle w:val="Qxbokuzi"/>'
        '<w:rFonts w:ascii="Varn Qxbokuzi Serif" w:hAnsi="Arial" w:cs="Times New Roman"/></w:rPr>'
        "<w:t>Assessment: seropositive RA; methotrexate 15 mg weekly.</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr><w:r><w:t>Item</w:t></w:r></w:p>')
NUMBERING = (g._XML + f'<w:numbering {NS}><w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/>'
             '<w:numFmt w:val="custom" w:format="Varn Qxbokuzi 001"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum>'
             '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>')
RELS = (g._XML + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rIdS" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        '<Relationship Id="rIdN" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/numbering" Target="numbering.xml"/>'
        "</Relationships>")


@pytest.fixture(scope="module")
def word_download():
    data = g.build_docx({"word/document.xml": g.story("document", f"<w:body>{BODY}</w:body>"),
                         "word/styles.xml": STYLES, "word/numbering.xml": NUMBERING,
                         "word/_rels/document.xml.rels": RELS})
    doc, result = checked(DocxAdapter(), data)
    return write_docx_layout(data, doc, result)


def test_sec11_a_word_download_keeps_no_style_name_style_id_font_or_number_format_of_free_text(word_download):
    text = every_text(word_download)
    assert "Qxbokuzi" not in text and "Varn" not in text


def test_sec11_word_s_own_style_names_and_known_fonts_are_kept(word_download):
    with zipfile.ZipFile(io.BytesIO(word_download)) as package:
        styles = package.read("word/styles.xml").decode()
        body = package.read("word/document.xml").decode()
    for kept in ('w:styleId="Heading1"', 'w:val="heading 1"', 'w:styleId="ListParagraph"', 'w:val="List Paragraph"',
                 'w:styleId="TableGrid"', 'w:styleId="Heading1Char"', 'w:hAnsi="Calibri"'):
        assert kept in styles, kept
    assert 'w:hAnsi="Arial"' in body and 'w:cs="Times New Roman"' in body
    assert "<w:i/>" in styles                          # the renamed style keeps its formatting


# -- Excel: font and cell style names ------------------------------------------------------------------
def test_sec11_an_excel_download_keeps_no_unknown_font_or_cell_style_name():
    from documents import XlsxAdapter
    from documents.xlsx_layout import write_xlsx_layout

    styles = (g._XML + f'<styleSheet xmlns="{g._XL}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
              f'<font><b/><sz val="11"/><name val="{CANARY} Sans"/></font></fonts>'
              '<fills count="1"><fill><patternFill patternType="none"/></fill></fills><borders count="1"><border/></borders>'
              '<cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0"/><xf numFmtId="0" fontId="1"/></cellXfs>'
              f'<cellStyles count="3"><cellStyle name="Normal" xfId="0" builtinId="0"/><cellStyle name="20% - Accent1" xfId="0" builtinId="30"/>'
              f'<cellStyle name="{CANARY}" xfId="0" builtinId="3"/></cellStyles></styleSheet>')
    sheet = g._xl_sheet([(1, [g._xl_cell("A1", "Test"), g._xl_cell("B1", "Result")], False),
                         (2, [g._xl_cell("A2", "CRP"), g._xl_cell("B2", 12, style=1)], False)])
    data = g.build_xlsx([("Sheet1", sheet, False)], {"xl/styles.xml": styles})
    doc, result = checked(XlsxAdapter(), data)
    out = write_xlsx_layout(data, doc, result)
    text = every_text(out)
    assert "Qxbokuzi" not in text and "Varn" not in text
    assert 'name val="Calibri"' in text and "20% - Accent1" in text and "<b/>" in text
