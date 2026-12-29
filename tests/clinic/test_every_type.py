"""Every type of file the app reads, taken from one person to another at the clinic (D-62, D-33, R5.2, R7).

Sarah checks a file on one computer, downloads it with codes in place of the names and signs out. On another
computer Omar finds it by the patient's name and has it three ways: as Sarah saved it, with the real names back
in it, and the original byte for byte. Ann, who may only check files, gets the coded file and nothing else.
Last, a coded file that left the clinic and comes back as an upload gets its names back.

The coded and the restored files are read the way the app reads its own downloads before it releases them
(pages and pictures with text recognition), and so is what no page shows: the parts inside a Word or Excel
package, the notes and properties of a PDF, the fields of a picture. The same reading must see every seeded
detail in Sarah's own file, or finding none in the coded one would mean nothing.
Synthetic files only.
"""

from __future__ import annotations

import io
import random
import re
import zipfile
from types import SimpleNamespace

import pytest

from app.engine.registry import FORMATS_BY_KIND, KINDS, kind_of
from app.engine.service import MEDIA_TYPES
from documents import DocumentWriter, PageDownloadWriter, PdfAdapter, ocr
from tests.fixtures.synthetic import generate
from tests.fixtures.synthetic.generate import Fixture

PICTURES = ("png", "jpg", "tiff")
GENERALIZED = ("DATE", "AGE", "ZIP")                     # reduced to a year or an area: no code, so nothing comes back
needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")


def tiff_fax() -> Fixture:
    """Two pages in one file, as a fax is kept."""
    pages = [generate.text_picture(lines, size=40).convert("RGB") for lines in (
        generate.SCAN_LINES, ["Page two", "Assessment: knee pain, improving.", "Phone: (614) 555-0193"])]
    buffer = io.BytesIO()
    pages[0].save(buffer, format="TIFF", save_all=True, append_images=pages[1:])
    return Fixture("fax.tiff", buffer.getvalue(), list(generate.SCAN_GOLD))


CASES = {                                                # what it is: (the name it is added under, the file)
    "text": ("note.txt", generate.txt_note),
    "text saved by old Windows": ("note.txt", generate.txt_cp1252),
    "pasted text": ("pasted.txt", generate.txt_note),
    "markdown": ("note.md", generate.md_note),
    "csv": ("patients.csv", generate.csv_table),
    "json": ("record.json", generate.json_record),
    "word": ("note.docx", generate.docx_note),
    "word with a scan in it": ("letter.docx", generate.docx_with_picture),
    "excel": ("clinic_list.xlsx", generate.xlsx_table),
    "excel with hidden parts": ("patients.xlsx", generate.xlsx_workbook),
    "pdf": ("note.pdf", generate.pdf_note),
    "pdf with a scanned page": ("scan.pdf", generate.pdf_scan),
    "png": ("scan.png", generate.png_scan),
    "jpg": ("scan.jpg", generate.jpg_photo_of_note),
    "jpeg": ("SCAN.JPEG", generate.jpg_photo_of_note),
    "tif": ("fax.tif", tiff_fax),
    "tiff": ("fax.tiff", tiff_fax),
}
READ_WITH_OCR = ("word with a scan in it", "pdf", "pdf with a scanned page", "png", "jpg", "jpeg", "tif", "tiff")
every_type = pytest.mark.parametrize(
    "case", [pytest.param(case, marks=needs_ocr if case in READ_WITH_OCR else ()) for case in CASES])


def text_of(data: bytes, kind: str) -> str:
    """Everything a file says, in lower case: read as the app's final check reads a download, with what is not shown."""
    if kind == "pdf":
        unseen = "\n".join(unit.text for unit in PdfAdapter().read(data, "check").units)
        return f"{PageDownloadWriter().read_back(data, kind).decode()}\n{unseen}".lower()
    if kind in PICTURES:
        return f"{PageDownloadWriter().read_back(data, kind).decode()}\n{data.decode('latin-1')}".lower()
    said = [piece for _, piece in DocumentWriter().read_back(data, kind)]
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as package:
            said += [name.encode() + b"\n" + package.read(name) for name in package.namelist()]
    return "\n".join(piece.decode("utf-8-sig", "replace") for piece in said).lower()


def puts_out(who, name: str, data: bytes, origin: str = "file") -> bytes:
    """Adds a file, hides everything asked about, approves it and downloads it in its own type: the bytes saved."""
    job = who.call("POST", "/jobs", files={"file": (name, data, "application/octet-stream")}, data={"origin": origin})
    assert job.status_code == 201, job.text
    path, kind = f"/jobs/{job.json()['job_id']}", kind_of(name)
    assert job.json()["export_formats"][0] == kind
    while asked := [item for unit in who.call("GET", f"{path}/view").json()["units"]
                    for item in unit["highlights_original"] if item["status"] == "review"]:
        hidden = who.call("POST", f"{path}/findings/{asked[0]['finding_id']}", json={"action": "remove"})
        assert hidden.status_code == 200, hidden.text
    assert who.call("POST", f"{path}/approve", json={"attestation": True}).status_code == 200
    saved = who.call("POST", f"{path}/export", json={"format": kind})
    assert saved.status_code == 200, saved.text
    return saved.content


def patient_of(fixture: Fixture) -> str:
    return next(g["value"] for g in fixture.gold if g["category"] == "PATIENT")


def named(answer, word: str, kind: str) -> None:
    """The answer is a file of this type under a neutral name."""
    assert answer.status_code == 200, answer.text
    assert re.fullmatch(rf'attachment; filename="{word}_\d{{4}}-\d{{2}}-\d{{2}}_\d{{4}}\.{kind}"',
                        answer.headers["content-disposition"])
    assert answer.headers["content-type"].split(";")[0] == MEDIA_TYPES[kind]


def names_are_back(answer, fixture: Fixture, kind: str) -> None:
    """The patient's name is back and, where codes are text, every other detail a code stood for."""
    named(answer, "restored", kind)
    said = text_of(answer.content, kind)
    assert patient_of(fixture).lower() in said and int(answer.headers["x-restored-count"]) >= 1
    if kind not in PICTURES:                             # in a picture, which small codes are read depends on Tesseract
        # What was typed into a PDF's form fields is in no PDF download (contracts.PageWriter): only the original has it.
        coded = [g["value"] for g in fixture.gold
                 if not g["hidden"] and g["category"] not in GENERALIZED and g["where"] != "form_field"]
        assert [value for value in coded if value.lower() not in said] == []
        assert answer.headers["x-unknown-count"] == "0"


@pytest.fixture()
def same_codes(monkeypatch):
    """The same codes in every run: text recognition misreads one random code in some hundreds, and says so."""
    monkeypatch.setattr("deid.vault.tokens.secrets", SimpleNamespace(choice=random.Random(62).choice))


def test_d62_every_type_the_app_reads_is_tried_here():
    assert {"." + name.rsplit(".", 1)[1].lower() for name, _ in CASES.values()} == set(KINDS)
    assert {kind_of(name) for name, _ in CASES.values()} == set(FORMATS_BY_KIND)


@every_type
def test_d62_a_second_person_has_the_file_the_names_and_the_original(clinic, same_codes, case):
    name, make = CASES[case]
    fixture, kind = make(), kind_of(name)
    sarah = clinic.set_up()
    omar, ann = clinic.add(sarah, "omar"), clinic.add(sarah, "ann", roles=("check",), name="Ann Wu")
    saved = puts_out(sarah, name, fixture.data, "paste" if case == "pasted text" else "file")
    assert sarah.call("DELETE", "/session").status_code == 204                     # gone home: her open files are closed

    found = omar.search(patient_of(fixture)).json()["items"]
    assert len(found) == 1 and found[0]["kind"] == kind and found[0]["original"] is True
    assert patient_of(fixture) in found[0]["patients"] and found[0]["made_by"] == "Sarah Lee"
    file = f"/shared/{found[0]['file_id']}"

    coded = omar.call("GET", file)
    named(coded, "deidentified", kind)
    assert coded.content == saved
    before, after = text_of(fixture.data, kind), text_of(coded.content, kind)
    assert [value for value in fixture.values() if value.lower() not in before] == []    # this reading misses nothing
    assert after.strip() and [value for value in fixture.values() if value.lower() in after] == []

    names_are_back(omar.call("POST", f"{file}/names"), fixture, kind)

    original = omar.call("POST", f"{file}/original")
    named(original, "original", kind)
    assert original.content == fixture.data

    listed = ann.search()
    seen = listed.json()["items"]
    assert len(seen) == 1 and seen[0]["original"] is False and seen[0]["patients"] == []
    assert not any(value in listed.text for value in fixture.values())
    assert ann.search(patient_of(fixture)).json()["items"] == []
    assert ann.call("GET", file).content == saved
    for real in ("names", "original"):
        refused = ann.call("POST", f"{file}/{real}")
        assert refused.status_code == 403 and refused.json()["code"] == "not_allowed"


@pytest.mark.parametrize("case", ["text", "word", "excel", pytest.param("pdf", marks=needs_ocr)])
def test_d62_a_coded_file_that_left_the_clinic_and_comes_back_gets_its_names(clinic, case):
    name, make = CASES[case]
    fixture, kind = make(), kind_of(name)
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar", roles=("restore",))
    saved = puts_out(sarah, name, fixture.data)
    sarah.call("DELETE", f"/shared/{sarah.search().json()['items'][0]['file_id']}")  # only the copy outside is left
    assert omar.search().json()["items"] == []

    upload = (f"From the specialist.{kind}", saved, "application/octet-stream")
    back = omar.call("POST", "/restore/file", files={"file": upload})
    names_are_back(back, fixture, kind)
