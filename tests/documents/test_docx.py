"""Word adapter and inventory (R3.4, R3.6, R3.7). Synthetic data only; files are built in memory."""

import io
import zipfile

from contracts import DocumentAdapter
from documents import DocxAdapter, collect_hidden, unsupported_parts
from documents.inventory import classify_docx_part
from tests.fixtures.synthetic import generate
from tests.fixtures.synthetic.generate import build_docx, minimal_docx, para, story


def read(data: bytes):
    doc = DocxAdapter().read(data, "job-1")
    assert doc.validate() == []
    return doc


def by_part(doc, part):
    return [u for u in doc.units if u.locator.part == part]


def test_r3_4_every_seeded_identifier_is_in_a_unit():
    fixture = generate.docx_note()
    doc = read(fixture.data)
    assert isinstance(DocxAdapter(), DocumentAdapter)
    assert doc.unsupported == [] and doc.source_type == "docx"
    for item in fixture.gold:
        holders = [u for u in doc.units if item["value"] in u.text]
        assert holders, f"{item['where']} value is missing from the adapter output"
        if item["hidden"]:
            assert any(u.hidden for u in holders)


def test_r3_4_body_tables_headers_footers_footnotes_are_visible_units():
    doc = read(generate.docx_note().data)
    assert by_part(doc, "header1")[0].text == "Patient: Maria Gonzalez  DOB: 03/14/1961"
    assert by_part(doc, "footer1")[0].text.endswith("frontdesk.lakeview@example.org")
    assert by_part(doc, "footnotes")[0].text == "Prior MRN: 5519027"
    cells = {(u.locator.table, u.locator.row, u.locator.col): u.text for u in by_part(doc, "body")
             if u.locator.table is not None}
    assert cells[(0, 1, 1)] == "DOB: 03/14/1961" and cells[(0, 2, 0)] == "Phone"
    visible = [u for u in doc.units if not u.hidden]
    assert all(u.locator.kind == "docx_part" for u in visible)
    assert [u.locator.part for u in visible][0] == "header1" and visible[-1].locator.part == "footer1"


def test_r3_4_tracked_changes_current_text_visible_previous_text_hidden():
    doc = read(generate.docx_note().data)
    current = [u for u in by_part(doc, "body") if u.text.startswith("Pharmacy phone")]
    assert [u.text for u in current] == ["Pharmacy phone: on file"]
    previous = by_part(doc, "tracked_delete")
    assert [u.text for u in previous] == ["Pharmacy phone: (419) 555-0111"] and previous[0].hidden
    assert previous[0].locator.paragraph == current[0].locator.paragraph


def test_r3_4_comments_and_their_authors_are_hidden_units():
    doc = read(generate.docx_note().data)
    comments = by_part(doc, "comments")
    assert comments and all(u.hidden for u in comments) and "(419) 555-0147" in comments[0].text
    fields = {u.locator.field: u for u in doc.units if u.locator.kind == "metadata"}
    assert fields["comment_author"].text == "Dana Whitfield" and fields["comment_author"].column_category == "PERSON"
    assert fields["comment_initials"].text == "DW"
    assert fields["revision_author"].column_category == "PERSON"
    assert fields["revision_date"].text == "2026-02-03" and fields["revision_date"].column_category == "DATE"


def test_r3_4_file_properties_are_hidden_metadata_units():
    doc = read(generate.docx_note().data)
    fields = {u.locator.field: u for u in doc.units if u.locator.kind == "metadata"}
    assert fields["title"].text == "Follow-up for MRN: 4482913" and fields["title"].column_category is None
    assert fields["creator"].column_category == "PERSON" and fields["lastModifiedBy"].text == "Dana Whitfield"
    assert fields["Company"].column_category == "ORGANIZATION" and fields["Manager"].column_category == "PERSON"
    assert fields["created"].text == "2026-02-03" and fields["created"].column_category == "DATE"
    assert "Pages" not in fields and "Application" not in fields      # counts and software name: no text
    assert all(u.hidden for u in fields.values())


def test_r3_6_text_box_is_read_once_and_field_codes_links_descriptions_are_hidden():
    doc = read(generate.docx_note().data)
    boxes = [u for u in doc.units if u.text == "Email: m.gonzalez@example.org"]
    assert len(boxes) == 1 and not boxes[0].hidden               # the fallback copy is not read twice
    assert by_part(doc, "field_code")[0].text == 'HYPERLINK "mailto:records@example.org"'
    link = by_part(doc, "external_link")[0]
    assert link.hidden and link.column_category == "URL" and link.text.endswith("/patients/4482913")
    assert "Side note" in [u.text for u in by_part(doc, "alt_text")]


def test_r3_6_collect_hidden_lists_everything_that_is_not_body_text():
    doc = read(generate.docx_note().data)
    hidden = collect_hidden(doc)
    assert {u.unit_id for u in hidden} == {u.unit_id for u in doc.units if u.hidden}
    parts = {u.locator.part or u.locator.kind for u in hidden}
    assert {"comments", "tracked_delete", "field_code", "external_link", "metadata"} <= parts


def test_r3_4_runs_tabs_and_breaks_join_into_one_paragraph():
    body = ('<w:p><w:r><w:t>Patient: Maria Gon</w:t></w:r><w:r><w:t>zalez</w:t><w:tab/><w:t>MRN: 4482913</w:t>'
            '<w:br/><w:t>seen today</w:t></w:r></w:p>')
    doc = read(build_docx({"word/document.xml": story("document", f"<w:body>{body}</w:body>")}))
    assert [u.text for u in doc.units] == ["Patient: Maria Gonzalez\tMRN: 4482913\nseen today"]


def test_r3_6_other_parts_content_controls_and_settings_are_swept_into_hidden_units():
    control = ('<w:sdt><w:sdtPr><w:alias w:val="Referring physician"/><w:dropDownList>'
               '<w:listItem w:displayText="Alan Reyes" w:value="reyes"/></w:dropDownList></w:sdtPr>'
               f'<w:sdtContent>{para("Seen in clinic.")}</w:sdtContent></w:sdt>')
    doc = read(build_docx({
        "word/document.xml": story("document", f"<w:body>{control}</w:body>"),
        "word/settings.xml": story("settings", '<w:docVars><w:docVar w:name="pt" w:val="MRN: 4482913"/></w:docVars>'),
        "word/people.xml": story("people", '<w:person w:author="Dana Whitfield"/>'),
        "customXml/item1.xml": "<form><patient>Maria Gonzalez</patient><note>MRN: 4482913</note></form>",
        "word/charts/chart1.xml": '<c xmlns:a="urn:a"><v>Owen Bradley</v><a:p><a:r><a:t>Gout </a:t></a:r>'
                                  "<a:r><a:t>visits</a:t></a:r></a:p></c>",
        "docProps/custom.xml": '<Properties><property name="Chart number"><lpwstr>MRN: 5519027</lpwstr></property>'
                               "</Properties>",
    }))
    assert doc.unsupported == []
    assert [u.text for u in doc.units if not u.hidden] == ["Seen in clinic."]
    hidden = [u.text for u in collect_hidden(doc)]
    for expected in ("Referring physician", "Alan Reyes", "reyes", "MRN: 4482913", "pt", "Dana Whitfield",
                     "Maria Gonzalez", "Owen Bradley", "Gout visits", "Chart number", "MRN: 5519027"):
        assert expected in hidden, expected


def test_r3_7_embedded_objects_macros_and_unknown_parts_block_without_quoting_names():
    doc = read(generate.docx_with_embedded_object().data)
    assert len(doc.unsupported) == 1 and "embedded object" in doc.unsupported[0]
    assert any("Maria Gonzalez" in u.text for u in doc.units)        # the readable text is still shown
    doc = read(minimal_docx("Seen today.", **{"word/vbaProject.bin": b"x", "word/gonzalez_scan.dat": b"x"}))
    assert len(doc.unsupported) == 2 and not any("gonzalez" in d.lower() for d in doc.unsupported)
    assert unsupported_parts(["word/document.xml", "word/styles.xml", "word/theme/theme1.xml"]) == []
    assert classify_docx_part("docMetadata/LabelInfo.xml") == "sweep"
    assert classify_docx_part("word/afchunk.htm") == "unsupported"


def test_r3_7_pictures_give_a_warning():
    doc = read(minimal_docx("Seen today.", **{"word/media/image1.png": b"\x89PNG synthetic"}))
    assert doc.unsupported == [] and len(doc.warnings) == 1 and "ictures" in doc.warnings[0]


def test_r3_7_files_that_are_not_word_packages_are_unsupported():
    plain_zip = io.BytesIO()
    with zipfile.ZipFile(plain_zip, "w") as package:
        package.writestr("notes.txt", "Patient: Maria Gonzalez")
    truncated = generate.docx_note().data[:400]
    for data in (b"", b"Patient: Maria Gonzalez", b"\xd0\xcf\x11\xe0 old or protected file", plain_zip.getvalue(),
                 truncated):
        doc = read(data)
        assert doc.units == [] and len(doc.unsupported) == 1


def test_r3_7_document_type_declarations_and_broken_parts_fail_closed():
    bomb = ('<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "Maria Gonzalez">]>'
            f'<w:document xmlns:w="{generate.W}"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>')
    doc = read(build_docx({"word/document.xml": bomb}))
    assert doc.units == [] and len(doc.unsupported) == 1
    doc = read(minimal_docx("Seen today.", **{"word/comments.xml": "<w:comments"}))
    assert [u.text for u in doc.units] == ["Seen today."] and len(doc.unsupported) == 1


def test_r3_7_oversized_parts_are_refused(monkeypatch):
    import documents.docx_adapter as module
    monkeypatch.setattr(module, "MAX_PART_BYTES", 200)
    doc = read(minimal_docx("Seen today. " * 100))
    assert doc.units == [] and len(doc.unsupported) == 1 and "large" in doc.unsupported[0]


def test_sec_4_adapters_do_not_touch_the_file_system(monkeypatch):
    import builtins
    import tempfile

    def refuse(*args, **kwargs):
        raise AssertionError("adapter tried to open a file")
    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(tempfile, "mkstemp", refuse)
    monkeypatch.setattr(tempfile, "NamedTemporaryFile", refuse)
    assert read(generate.docx_note().data).units
