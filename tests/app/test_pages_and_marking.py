"""Page pictures, covered areas, page downloads, marking every place and taking a mark back,
through the engine service with the real adapters and writers (contract 0.3.0, D-32).
Synthetic data only."""

import io
import zipfile

import pytest
from PIL import Image

from app.engine.main import default_registry
from documents import ocr, pages
from tests.fixtures.synthetic import generate

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


def send(client, fixture):
    created = client.post("/v1/jobs", files={"file": (fixture.name, fixture.data, "application/octet-stream")})
    assert created.status_code == 201, created.text
    return created.json()["job_id"]


def view(client, jid):
    return client.get(f"/v1/jobs/{jid}/view").json()


def clear_review(client, jid):
    for u in view(client, jid)["units"]:
        for h in u["highlights_original"]:
            if h["status"] == "review":
                client.post(f"/v1/jobs/{jid}/findings/{h['finding_id']}", json={"action": "remove"})


def download(client, jid, fmt):
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    return client.post(f"/v1/jobs/{jid}/export", json={"format": fmt})


# -- pages and covered areas ------------------------------------------------------------------------
@needs_ocr
def test_d32_the_view_of_a_pdf_lists_its_pages_and_where_each_item_is(client):
    jid = send(client, generate.pdf_scan())
    v = view(client, jid)
    assert [p["number"] for p in v["pages"]] == [1, 2] and v["areas"] == []
    ids = {h["finding_id"] for u in v["units"] for h in u["highlights_original"]}
    assert v["page_boxes"] and {b["finding_id"] for b in v["page_boxes"]} <= ids
    assert all(len(b["box"]) == 4 for b in v["page_boxes"])
    assert view(client, send(client, generate.txt_note()))["pages"] == []


@needs_ocr
def test_d32_a_page_picture_is_a_png_of_the_original_or_the_version_to_share(client):
    jid = send(client, generate.pdf_scan())
    for version in ("original", "shared"):
        r = client.get(f"/v1/jobs/{jid}/pages/2?version={version}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
        assert r.headers["cache-control"] == "no-store"
        text = ocr.read_back(Image.open(io.BytesIO(r.content)))
        assert ("Harriet" in text) == (version == "original")
    assert client.get(f"/v1/jobs/{jid}/pages/3").json()["code"] == "page_not_found"
    assert client.get(f"/v1/jobs/{jid}/pages/1?version=raw").status_code == 422
    txt = send(client, generate.txt_note())
    assert client.get(f"/v1/jobs/{txt}/pages/1").status_code == 404


@needs_ocr
def test_d32_an_area_the_reviewer_covers_is_in_the_pdf_download_and_can_be_uncovered(client):
    jid = send(client, generate.pdf_note())
    clear_review(client, jid)
    bad = client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [10, 10, 10.5, 10.5]})
    assert bad.json()["code"] == "invalid_area"
    assert client.post(f"/v1/jobs/{jid}/areas", json={"page": 7, "box": [0, 0, 50, 50]}).status_code == 404
    keep = client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [400, 300, 600, 400]}).json()
    assert keep["state"] == "NEEDS_REVIEW"
    gone = client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [60, 60, 400, 90]})
    assert gone.status_code == 200
    areas = view(client, jid)["areas"]
    assert [a["area_id"] for a in areas] == ["a1", "a2"]
    assert client.delete(f"/v1/jobs/{jid}/areas/a1").status_code == 200
    assert client.delete(f"/v1/jobs/{jid}/areas/a1").json()["code"] == "area_not_found"
    assert [a["area_id"] for a in view(client, jid)["areas"]] == ["a2"]
    out = download(client, jid, "pdf")
    assert out.status_code == 200 and out.headers["content-type"] == "application/pdf"
    assert out.headers["content-disposition"].endswith('.pdf"')
    page = pages.render_pdf_page(out.content, 1, 150).convert("L")
    assert max(page.crop((int(80 * 150 / 72), int(65 * 150 / 72), int(380 * 150 / 72), int(85 * 150 / 72))).getdata()) < 120
    # no change once approved
    assert client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [0, 0, 50, 50]}).json()["code"] == "wrong_state"


@needs_ocr
@pytest.mark.parametrize("make, fmt", [(generate.pdf_scan, "pdf"), (generate.png_scan, "png"),
                                       (generate.png_scan, "pdf")], ids=["scan.pdf", "scan.png", "png-as-pdf"])
def test_d32_a_page_download_is_checked_again_as_written_and_shows_no_seeded_value(client, make, fmt):
    fixture = make()
    jid = send(client, fixture)
    clear_review(client, jid)
    out = download(client, jid, fmt)
    assert out.status_code == 200, out.text
    text = default_registry().page_writer.read_back(out.content, fmt).decode()
    assert not [v for v in fixture.values() if v.lower() in text.lower()]


@needs_ocr
def test_d32_a_page_download_is_refused_without_text_recognition(client):
    jid = send(client, generate.pdf_scan())
    clear_review(client, jid)
    client.app.state.service.registry.ocr_available = lambda: False
    out = download(client, jid, "pdf")
    assert out.status_code == 422 and out.json()["code"] == "needs_ocr"
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).status_code == 200


def test_d40_a_typed_pdf_still_downloads_as_a_pdf_without_text_recognition(client):
    """A Mac without Tesseract, or a build made without it: the page download cannot be re-scanned,
    so a typed PDF comes back as a new PDF built from its redacted text, checked like any download."""
    from documents import PdfAdapter
    fixture = generate.pdf_note()
    client.app.state.service.registry.ocr_available = lambda: False
    jid = send(client, fixture)
    clear_review(client, jid)
    out = download(client, jid, "pdf")
    assert out.status_code == 200, out.text
    assert out.headers["content-type"] == "application/pdf" and out.content.startswith(b"%PDF-1.4")
    back = PdfAdapter().read(out.content, "read-back")
    assert back.unsupported == [] and not any(u.hidden for u in back.units)      # no properties, notes or links
    text = "\n".join(u.text for u in back.units)
    assert "methotrexate 15 mg weekly" in text and "[PATIENT-" in text      # clinical text kept, codes in place
    assert not [g["value"] for g in fixture.gold if g["value"] in text]


def test_d32_page_formats_exist_only_for_files_with_pages(client):
    jid = send(client, generate.txt_note())
    clear_review(client, jid)
    assert download(client, jid, "pdf").json()["code"] == "format_not_allowed"


@needs_ocr
def test_d32_a_page_download_with_a_seeded_leak_is_stopped(client, monkeypatch):
    fixture = generate.png_scan()
    jid = send(client, fixture)
    clear_review(client, jid)
    writer = client.app.state.service.registry.page_writer
    real = writer.write

    def leaky(source, doc, result, areas, fmt):           # a writer that forgot to paint
        return pages.picture_frame(source, 1).save(buf := io.BytesIO(), format="PNG") or buf.getvalue()

    monkeypatch.setattr(writer, "write", leaky)
    out = download(client, jid, "png")
    assert out.status_code == 409 and out.json()["code"] == "export_blocked"
    monkeypatch.setattr(writer, "write", real)


# -- workbooks --------------------------------------------------------------------------------------
def test_d32_a_workbook_download_keeps_sheets_rows_and_columns_with_neutral_sheet_names(client):
    fixture = generate.xlsx_table()
    jid = send(client, fixture)
    clear_review(client, jid)
    out = download(client, jid, "xlsx")
    assert out.status_code == 200, out.text
    with zipfile.ZipFile(io.BytesIO(out.content)) as package:
        names = package.namelist()
        sheet = package.read("xl/worksheets/sheet1.xml").decode()
        workbook = package.read("xl/workbook.xml").decode()
    assert "Clinic list" not in workbook and 'name="Sheet1"' in workbook
    assert not [n for n in names if "comments" in n or "docProps" in n]
    assert "Charges" in sheet and "120.5" in sheet and "Follow-up for RA" in sheet
    assert not [v for v in fixture.values() if v in sheet]
    assert "1961" in sheet and "1961-03-14" not in sheet


def test_d32_a_workbook_download_with_a_seeded_leak_is_stopped(client, monkeypatch):
    jid = send(client, generate.xlsx_table())
    clear_review(client, jid)
    writer = client.app.state.service.registry.writer
    real = writer.read_back
    monkeypatch.setattr(writer, "read_back", lambda data, fmt: real(data, fmt) + [(None, b"Phone: (419) 555-0182\n")])
    assert download(client, jid, "xlsx").json()["code"] == "export_blocked"


# -- marking every place and taking a mark back -------------------------------------------------------
# "plumlantern" is a word no detector reports: only the reviewer knows that it identifies somebody.
NOTE = (b"Seen with Bramblewick Okonkwo-Pyle today.\n"
        b"Bramblewick Okonkwo-Pyle will call back. The gate word is plumlantern.\n"
        b"Copy to bramblewick okonkwo-pyle; plumlantern again.\n")


def first(v, text):
    for u in v["units"]:
        at = u["original"].find(text)
        if at >= 0:
            return u["unit_id"], at, at + len(text)
    raise AssertionError(text)


def test_d32_marking_every_place_replaces_the_same_words_everywhere(client):
    jid = send(client, generate.Fixture("visit.txt", NOTE))
    unit, a, b = first(view(client, jid), "plumlantern")
    r = client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit, "start": a, "end": b, "category": "ID",
                                                    "everywhere": True})
    assert r.status_code == 200
    unit, a, b = first(view(client, jid), "Bramblewick Okonkwo-Pyle")
    client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit, "start": a, "end": b, "category": "PERSON",
                                                "everywhere": True})
    clear_review(client, jid)
    text = download(client, jid, "txt").text
    assert "plumlantern" not in text and "bramblewick" not in text.lower() and "okonkwo" not in text.lower()


def test_d32_marking_one_place_leaves_the_other_codes(client):
    jid = send(client, generate.Fixture("visit.txt", NOTE))
    unit, a, b = first(view(client, jid), "plumlantern")
    client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit, "start": a, "end": b, "category": "ID"})
    redacted = "\n".join(u["redacted"] for u in view(client, jid)["units"])
    assert redacted.count("plumlantern") == 1


def test_d32_a_mark_the_reviewer_added_can_be_taken_back_with_the_mentions_it_found(client):
    jid = send(client, generate.Fixture("visit.txt", NOTE))
    unit, a, b = first(view(client, jid), "Bramblewick Okonkwo-Pyle")
    client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit, "start": a, "end": b, "category": "PERSON"})
    v = view(client, jid)
    added = next(h for u in v["units"] for h in u["highlights_original"] if h["status"] == "added_by_user")
    assert "Bramblewick" not in "\n".join(u["redacted"] for u in v["units"])          # later mentions linked too
    auto = next((h for u in v["units"] for h in u["highlights_original"] if h["status"] == "auto"), None)
    r = client.post(f"/v1/jobs/{jid}/findings/{added['finding_id']}", json={"action": "undo"})
    assert r.status_code == 200
    v = view(client, jid)
    assert "Bramblewick Okonkwo-Pyle" in "\n".join(u["redacted"] for u in v["units"])
    assert not [h for u in v["units"] for h in u["highlights_original"] if "propagation" in str(h)]
    if auto is not None and auto["finding_id"] in {h["finding_id"] for u in v["units"] for h in u["highlights_original"]}:
        refused = client.post(f"/v1/jobs/{jid}/findings/{auto['finding_id']}", json={"action": "undo"})
        assert refused.json()["code"] == "not_a_review_item"


# -- audit ---------------------------------------------------------------------------------------------
@needs_ocr
def test_d32_sec3_page_area_and_marking_calls_write_phi_free_audit_events(client, capsys):
    import json

    fixture = generate.pdf_scan()
    jid = send(client, fixture)
    client.get(f"/v1/jobs/{jid}/pages/1?version=shared")
    client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [400, 300, 600, 400]})
    client.delete(f"/v1/jobs/{jid}/areas/a1")
    v = view(client, jid)
    unit, a, b = first(v, "Rheumatology")
    added = client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit, "start": a, "end": b,
                                                        "category": "ORGANIZATION", "everywhere": True}).json()
    mark = next(h for u in view(client, jid)["units"] for h in u["highlights_original"] if h["status"] == "added_by_user")
    client.post(f"/v1/jobs/{jid}/findings/{mark['finding_id']}", json={"action": "undo"})
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    events = [r["event"] for r in records]
    for event in ("page_view", "area_added", "area_removed", "finding_added", "decision"):
        assert event in events, event
    fields = json.dumps([{k: v for k, v in r.items() if k not in ("request_id", "ts")} for r in records])
    for raw in [g["value"] for g in fixture.gold] + ["Rheumatology", fixture.name, jid, mark["finding_id"]]:
        assert raw not in fields
    assert added["state"] == "NEEDS_REVIEW"
