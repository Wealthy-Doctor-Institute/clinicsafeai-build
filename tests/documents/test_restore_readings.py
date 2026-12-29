"""Restore file on a picture or page (QA-014 and QA-043 of the retest on 1.3.1; D-32, D-44; R7.2): a
page is read at more than one size, because the readings miss different codes; an ordinary word
with a dash is no code. Synthetic data only."""
import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from documents import ocr
from documents.restore import MAX_CODE_VARIANTS, READ_UPSCALE_BELOW, FileRestore, _look_alikes, _restore_picture

WIDTH, HEIGHT = 600, 40


def picture(width=WIDTH, height=HEIGHT):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def line(*texts, scale=1):
    """Words on one line, 100 pixels apart, in the pixels of a picture `scale` times the file's size."""
    return [ocr.Word(text, (10 * scale + 150 * scale * k, 10 * scale, (10 + 140) * scale + 150 * scale * k, 30 * scale), 90, 1, 1, 1)
            for k, text in enumerate(texts)]


def readings(monkeypatch, doubled, as_it_is, tripled=None, width=WIDTH):
    """Text recognition answers by the size of the picture it is given: the file at twice its size, as it
    is, or at three times its size (by default the doubled reading, moved to that size)."""
    asked = []
    if tripled is None:
        tripled = [ocr.Word(w.text, tuple(v * 1.5 for v in w.box), w.confidence, w.block, w.paragraph, w.line) for w in doubled]

    def read_words(image):
        asked.append(image.size)
        return {2 * width: doubled, 3 * width: tripled}.get(image.width, as_it_is)

    monkeypatch.setattr(ocr, "read_words", read_words)
    monkeypatch.setattr(ocr, "available", lambda: True)
    return asked


def vault(**codes):
    return lambda token: codes.get(token.strip("[]").replace("-", "_"))


def test_qa014_a_small_picture_is_read_twice_and_a_code_one_reading_misses_is_restored(monkeypatch):
    # Measured on picture downloads: at twice the size "J" was read as a yen sign; as it is, only "0" as "O".
    asked = readings(monkeypatch, line("MRN:", "[MRN-EOCPY¥]", "Phone:", scale=2), line("MRN:", "[MRN-EOCPYJ]", "Phone:"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(MRN_E0CPYJ="4482913"))
    assert (restored, unknown) == (1, [])
    assert asked == [(2 * WIDTH, 2 * HEIGHT), (WIDTH, HEIGHT)]


def test_qa014_a_code_read_at_twice_the_size_is_not_restored_or_counted_again(monkeypatch):
    readings(monkeypatch, line("MRN:", "[MRN-7K3Q9F]", scale=2), line("MRN:", "4482913"))     # second reading: the value now on the page
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(MRN_7K3Q9F="4482913"))
    assert (restored, unknown) == (1, [])


def test_qa014_a_code_no_reading_gives_is_reported_once(monkeypatch):
    asked = readings(monkeypatch, line("MRN:", "[MRN-EOCPY¥]", scale=2), line("MRN:", "[MRN-E0CP¥J]"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(MRN_ZZZZZZ="4482913"))
    assert restored == 0 and len(unknown) == 1 and "MRN" in unknown[0]
    assert [size[0] for size in asked] == [2 * WIDTH, WIDTH, 3 * WIDTH]        # read a third time, larger


def test_qa014_a_third_larger_reading_restores_what_two_readings_missed(monkeypatch):
    readings(monkeypatch, line("MRN:", "[MRN-EOCPY¥]", scale=2), line("MRN:", "[MRN-E0CP¥J]"),
             tripled=line("MRN:", "[MRN-E0CPYJ]", scale=3))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(MRN_E0CPYJ="4482913"))
    assert (restored, unknown) == (1, [])


def test_qa014_a_code_from_another_computer_is_reported_once_from_two_readings(monkeypatch):
    readings(monkeypatch, line("MRN:", "[MRN-7K3Q9F]", scale=2), line("MRN:", "[MRN-7K3Q9F]"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault())
    assert (restored, unknown) == (0, ["[MRN-7K3Q9F]"])


def test_qa014_a_stray_character_in_front_of_the_bracket_is_left_out(monkeypatch):
    readings(monkeypatch, line("MRN:", "I[MRN-RVY1YE]", scale=2), line("MRN:", "I[MRN-RVY1YE]"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(MRN_RVY1YE="4482913"))
    assert (restored, unknown) == (1, [])


def test_qa014_a_nine_read_as_a_capital_o_is_found():
    assert "5CCR9X" in _look_alikes("5CCROX", 2)[:MAX_CODE_VARIANTS]
    assert "JG9N0Z" in _look_alikes("JGONOZ", 2)[:MAX_CODE_VARIANTS]


def test_qa014_a_large_picture_or_a_pdf_page_is_read_once_and_again_larger_only_for_an_unread_code(monkeypatch):
    wide = READ_UPSCALE_BELOW + 40
    asked = readings(monkeypatch, [], line("MRN:", "4482913"), width=wide)
    FileRestore().restore(picture(wide, 60), "png", vault())
    assert asked == [(wide, 60)]
    asked = readings(monkeypatch, line("MRN:", "[MRN-E0CPYJ]", scale=2), line("MRN:", "[MRN-EOCPY¥]"), width=wide)
    _, restored, unknown = FileRestore().restore(picture(wide, 60), "png", vault(MRN_E0CPYJ="4482913"))
    assert (restored, unknown) == (1, []) and asked == [(wide, 60), (2 * wide, 120)]
    found = type("Found", (), {"probe": lambda self, token: None, "value": lambda self, token: None})()
    asked = readings(monkeypatch, [], line("MRN:", "[MRN-EOCPY¥]"), width=9000)
    _restore_picture(Image.new("RGB", (9000, 6000), "white"), found, upscale=False)        # too large to read at a larger size
    assert asked == [(9000, 6000)]


@pytest.mark.parametrize("word", ["non-smoker", "(non-smoker)", "post-partum", "self-reported", "Jean-Pierre", "anti-nuclear",
                                  "patient-focused", "doctor-patient", "PATIENT-DRIVEN", "methotrexate-induced,"])
def test_qa043_an_ordinary_word_with_a_dash_is_not_counted_as_a_code(monkeypatch, word):
    readings(monkeypatch, line("Patient", "is", word, scale=2), line("Patient", "is", word))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(PATIENT_7K3Q9F="Maria Gonzalez"))
    assert (restored, unknown) == (0, [])


def test_qa043_a_code_without_its_brackets_is_still_restored(monkeypatch):
    readings(monkeypatch, line("Patient:", "PATIENT-7K3Q9F", scale=2), line("Patient:", "PATIENT-7K3Q9F"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(PATIENT_7K3Q9F="Maria Gonzalez"))
    assert (restored, unknown) == (1, [])


# -- the commonest misreadings of a typed page (300 typed-PDF downloads: 15 left a code, 10 of them cut in two) --
@pytest.mark.parametrize("words, issued", [
    (("[PATIENT-D69AF", "1]"), "D69AF1"), (("[PATIENT-DT", "1F4Q]"), "DT1F4Q"), (("[PATIENT-N5T", "102]"), "N5T1Q2"),
    (("[PATIENT-", "7K3Q9F]"), "7K3Q9F"), (("[PATIENT", "-7K3Q9F]"), "7K3Q9F"),
    (("[PATIENT-3NVOW'1]",), "3NV0W1"), (("[PATIENT-Y1W1WD)]",), "Y1W1WD"), (("[PATIENT-MA9W,JO]",), "MA9WJ0"),
    (("[PATIENT-AQWS6B]",), "A9WS6B"), (("[PATIENT-HRHNGE]",), "HRHN3E"), (("[PATIENT-ZHHCMy]",), "ZHHCMJ"),
    (("[PATIENT-5FP1MX!]",), "5FP1MX"), (("[PATIENT-M52WKé6]",), "M52WK6"), (("[PATIENT-M52WKé]",), "M52WK6"),
    (("[PATIENT-TASKJP]",), "TA3KJP"), (("[PATIENT-V9TARA]",), "J9TARA"), (("[PATIENT-K53V3E]",), "K53V3G"),
])
def test_qa014_a_code_cut_in_two_or_read_with_marks_or_look_alikes_is_restored(monkeypatch, words, issued):
    readings(monkeypatch, line("Patient:", *words, "MRN:", scale=2), line("Patient:", *words, "MRN:"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault(**{f"PATIENT_{issued}": "Maria Gonzalez"}))
    assert (restored, unknown) == (1, [])


def test_qa014_a_code_cut_in_two_that_this_computer_does_not_hold_is_reported_once(monkeypatch):
    readings(monkeypatch, line("Patient:", "[PATIENT-D69AF", "1]", scale=2), line("Patient:", "[PATIENT-D69AF", "1]"))
    _, restored, unknown = FileRestore().restore(picture(), "png", vault())
    assert restored == 0 and len(unknown) == 1 and unknown[0].startswith("[PATIENT-D69AF")


def test_qa043_two_ordinary_words_are_not_joined_into_a_code(monkeypatch):
    words = ("[see", "note]", "(follow-", "up)", "pre-", "existing", "[PATIENT", "name]")
    readings(monkeypatch, line(*words, scale=2), line(*words))
    _, restored, unknown = FileRestore().restore(picture(1400), "png", vault(PATIENT_7K3Q9F="Maria Gonzalez"))
    assert (restored, unknown) == (0, [])


# -- pages with sideways text (2026-12-28): 0 codes restored and 0 left was the answer, with names still hidden --
def test_d33_a_place_that_shows_only_the_type_is_counted_as_not_restored(monkeypatch):
    words = ("Phone:", "[PHONE]", "Seen", "by", "[DOCTOR],", "on", "[DATE]", "(phone)")        # a date is never restored
    asked = readings(monkeypatch, line(*words, scale=2), line(*words), width=1400)
    _, restored, unknown = FileRestore().restore(picture(1400), "png", vault())
    assert (restored, unknown) == (0, ["[PHONE]", "[DOCTOR],"]) and len(asked) == 2
    readings(monkeypatch, line("[PHONE]", "or", "[PHONE]", scale=2), line("[PHONE]", "or", "[PHONE]"), width=1400)
    assert len(FileRestore().restore(picture(1400), "png", vault())[2]) == 2       # two places, not one code


@pytest.mark.skipif(not ocr.available(), reason="Tesseract is not installed")
@pytest.mark.parametrize("turn", [90, 270])
@pytest.mark.parametrize("kind", ["png", "pdf"])
def test_d33_codes_on_a_sideways_page_are_read_at_its_turn(turn, kind):
    from documents import pages
    from documents.page_writer import save_pages

    page = Image.new("RGB", (1700, 1100), "white")
    draw = ImageDraw.Draw(page)
    for i, text in enumerate(["Patient: [PATIENT-7K3Q9F]", "Morning stiffness for 45 minutes.", "Takes methotrexate weekly.",
                              "Phone: [PHONE-7K3Q9F]", "Return in three months."]):
        draw.text((120, 120 + 90 * i), text, fill="black", font=ImageFont.load_default(size=36))
    data = save_pages([page.rotate(turn, expand=True)], kind)
    out, restored, unknown = FileRestore().restore(data, kind, vault(PATIENT_7K3Q9F="Maria Gonzalez", PHONE_7K3Q9F="419-555-0182"))
    assert (restored, unknown) == (2, [])
    back = pages.render_pdf_page(out, 1, 200) if kind == "pdf" else pages.open_picture(out).convert("RGB")
    assert back.height > back.width                                    # the page stays as it was given
    read = " ".join(w.text for w in ocr.read_words(back.rotate(-turn, expand=True)))
    assert "Maria Gonzalez" in read and "419-555-0182" in read and "methotrexate" in read
