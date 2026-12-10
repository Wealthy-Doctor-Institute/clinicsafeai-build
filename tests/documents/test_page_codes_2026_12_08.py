"""Codes on page downloads (QA-013, QA-014 of the 2026-12-08 run; D-32, D-44; R5.4, R7.2): a code is
written only where it can be read again, otherwise the item's type alone; what Restore names reads
on a page. Synthetic data only."""
import hashlib
import re

import pytest
from PIL import Image

from contracts import TOKEN_PATTERN
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import PageDownloadWriter, PdfAdapter, ocr, page_writer, pages
from documents.restore import MAX_CODE_VARIANTS, FileRestore, _look_alikes, _page_token, _PAGE_CODE, _UNREAD_CODE
from tests.fixtures.synthetic import generate

needs_ocr = pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
CODE = "[PATIENT-7K3Q9F]"


def checked(lines):
    builder = generate.PdfBuilder()
    builder.page(generate.text_stream(lines))
    data = builder.build()
    vault = InMemoryTokenVault()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    doc = PdfAdapter().read(data, "job-" + hashlib.sha256(data).hexdigest()[:8])
    return data, doc, engine.process_document(doc), engine, vault


def lookup_in(vault):
    def lookup(token):
        text, count, _ = vault.restore(token)
        return text if count == 1 else None
    return lookup


# -- what is written in a replacement's box -----------------------------------------------------------
def test_qa013_a_code_is_written_whole_only_where_it_stays_readable():
    height = 30
    font = page_writer._fitted_font(CODE, height, page_writer.TYPED_FILL, True)
    natural = page_writer._measure(font, CODE)
    for share, whole in ((1.2, True), (1.0, True), (0.9, True), (0.75, True), (0.66, False), (0.5, False)):
        label, used, width = page_writer._choose(CODE, "[PATIENT]", natural * share, height, page_writer.TYPED_FILL, True)
        assert (label == CODE) is whole, share
        if whole:                                           # never smaller than 0.7 of its natural width
            assert min(1.0, natural * share / width) * (width / natural) >= 0.69
        else:
            assert label == "[PATIENT]"
    assert page_writer._choose(CODE, "[PATIENT]", natural * 0.1, height, page_writer.TYPED_FILL, True) is None


def test_qa013_the_writer_counts_the_codes_it_cannot_show():
    _, doc, result, _, _ = checked(["Patient: Grace Liu  MRN: 4482913  DOB: 03/14/1961"])
    assert PageDownloadWriter().codes_not_shown(doc, result) == 2
    _, doc, result, _, _ = checked(["Patient: Grace Liu", "MRN: 4482913", "DOB: 03/14/1961"])
    assert PageDownloadWriter().codes_not_shown(doc, result) == 0       # room to the right of each item
    _, doc, result, _, _ = checked(["Follow-up visit, labs reviewed, plan unchanged."])
    assert PageDownloadWriter().codes_not_shown(doc, result) == 0


@needs_ocr
def test_qa013_d45_a_picture_download_with_codes_shown_by_type_reads_back_clean_and_a_pdf_shows_every_code():
    data, doc, result, engine, _ = checked(["SYNTHETIC TEST DATA - fictional.",
                                           "Patient: Grace Liu  MRN: 4482913  DOB: 03/14/1961"])
    writer = PageDownloadWriter()
    out = writer.write(data, doc, result, [], "png")                    # a picture download (D-32)
    labels = [f.replacement for f in result.findings if f.replacement]
    text = writer.read_back(out, "png", labels).decode()
    assert "Patient: [PATIENT] MRN: [MRN] DOB: 1961" in text
    assert engine.rescan_export(text.encode(), result, None) == []
    for seeded in ("Grace", "Liu", "4482913", "03/14"):
        assert seeded not in text
    pdf = writer.read_back(writer.write(data, doc, result, [], "pdf"), "pdf", labels).decode()
    assert all(code in pdf for code in labels if code.startswith("["))   # a PDF writes every code as text (D-45)


@needs_ocr
def test_qa014_every_code_a_download_shows_is_restored_and_none_is_left_unsaid():
    lines = ["SYNTHETIC TEST DATA - fictional.", "Patient: Margarethe Vogel-Lindqvist", "MRN: 4482913",
             "Phone: (419) 555-0182", "Seen with Christopher Guerrero-Whitfield for follow-up of joint pain."]
    data, doc, result, _, vault = checked(lines)
    writer = PageDownloadWriter()
    assert writer.codes_not_shown(doc, result) == 0
    out = writer.write(data, doc, result, [], "pdf")
    codes = {f.replacement for f in result.findings if re.fullmatch(TOKEN_PATTERN, f.replacement or "")}
    restored_file, restored, unknown = FileRestore().restore(out, "pdf", lookup_in(vault))
    assert restored == len(codes) >= 3 and unknown == []
    read = ocr.read_back(pages.render_pdf_page(restored_file, 1, 300))
    assert "Vogel" in read and "4482913" in read and "[PATIENT" not in read and "[MRN" not in read


# -- reading a code from a page -------------------------------------------------------------------------
class Found:
    def __init__(self, *tokens):
        self.tokens, self.tried, self.unknown = set(tokens), [], []

    def probe(self, token):
        self.tried.append(token)
        return "Maria Gonzalez" if token in self.tokens else None

    def value(self, token):
        if token not in self.tokens:
            self.unknown.append(token)
        return self.probe(token)


@pytest.mark.parametrize("read, issued", [
    ("xwsm3a", "XW3M3A"), ("1wgcaH", "1W9CQH"), ("wy5u99", "WY5J99"), ("8uwkCv", "8JWKCV"), ("OKsPv3", "0KSPV3"),
    ("8RJWva", "8RJWVQ"), ("cwkmsw", "GWKM8W"), ("o2xyws", "02XYW8"), ("308C3A", "3Q8C3A"), ("RKOWTO", "RK0WT0"),
    ("7K3Q9F", "7K3Q9F"), ("7k3q9f", "7K3Q9F"),
])
def test_qa014_a_code_read_in_small_letters_or_with_look_alikes_is_found(read, issued):
    variants = _look_alikes(read, 2)
    assert issued in variants[:MAX_CODE_VARIANTS] and len(variants) == len(set(variants))
    found = Found(f"[PATIENT-{issued}]")
    token, value = _page_token(_PAGE_CODE.fullmatch(f"[PATIENT-{read}]"), found)
    assert (token, value) == (f"[PATIENT-{issued}]", "Maria Gonzalez") and len(found.tried) <= MAX_CODE_VARIANTS + 1


def test_qa014_only_a_bounded_number_of_codes_is_tried_and_none_is_guessed():
    found = Found("[PATIENT-ZZZZZZ]")
    token, value = _page_token(_PAGE_CODE.fullmatch("[PATIENT-oooooo]"), found)      # every character doubtful
    assert value is None and len(found.tried) <= 2 * MAX_CODE_VARIANTS
    assert _page_token(_PAGE_CODE.fullmatch("[PATIENT-7K3Q9F]"), Found("[PATIENT-7K3Q9E]"))[1] is None
    assert _look_alikes("7K3Q9!", 2) == []                    # a character no code has and nothing looks like


def test_qa014_a_code_read_with_one_character_too_many_is_found():
    found = Found("[PATIENT-Z9XW4D]")
    assert _page_token(_PAGE_CODE.fullmatch("[PATIENT-z9xw4bD]"), found)[1] == "Maria Gonzalez"


@pytest.mark.parametrize("word, unread", [
    ("(parienr-reaon]", True), ("[PATIENT-7K3", True), ("Iman-ce2ers]", True), ("PATIENT-7K3Q9]", True),
    ("follow-up", False), ("x-ray", False), ("(non-smoker)", False), ("(follow-up", False), ("[1]", False),
    ("well-controlled,", False),
])
def test_qa014_a_word_with_the_shape_of_a_code_that_was_not_read_as_one_is_reported(word, unread):
    assert bool(_UNREAD_CODE.fullmatch(word)) is unread


def test_qa014_an_unread_code_on_a_page_is_counted(monkeypatch):
    words = [ocr.Word("Patient:", (10, 10, 90, 30), 95, 1, 1, 1), ocr.Word("(parienr-reaon]", (100, 10, 260, 30), 40, 1, 1, 1),
             ocr.Word("follow-up", (270, 10, 360, 30), 95, 1, 1, 1)]
    monkeypatch.setattr(ocr, "read_words", lambda picture: words)
    monkeypatch.setattr(ocr, "available", lambda: True)
    picture = Image.new("RGB", (400, 40), "white")
    import io
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    _, restored, unknown = FileRestore().restore(buffer.getvalue(), "png", lambda token: None)
    assert restored == 0 and unknown == ["(parienr-reaon]"]
