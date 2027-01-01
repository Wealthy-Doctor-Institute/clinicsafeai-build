"""F-19, F-20: Restore names gives back exactly what a code stood for, or says that it could not (plan 4.3). Invented data only."""
import io
import random

import pytest
from PIL import Image

from app.engine.service import _StoredCodes
from deid.vault import InMemoryTokenVault, SqlCipherVault
from documents import ocr
from documents.restore import FileRestore, _look_alikes
from tests.support.engine_run import run_table

KEY = bytes(range(32))
RNG = random.Random(19)
TYPED = ("MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID")


def _numbers(count: int) -> list[str]:
    return [str(RNG.randrange(10 ** 4, 10 ** 9)) for _ in range(count)]


# Two values that differ for a reader, by type: leading zeros, letters in a telephone number, the dots of an address.
APART = ([(kind, number, zeros + number) for kind, zeros, number in zip(TYPED * 3, ["0", "00", "000"] * 7, _numbers(21))]
         + [("PHONE", "1-800-FLOWERS", "1-800-DOCTORS"), ("FAX", "555-0182 ext. 1", "555-01821"), ("IP", "12.3.4.5", "1.23.4.5"),
            ("IP", "10.0.11.1", "10.0.1.11"), ("PATIENT", "John A. Smith", "John B. Smith"), ("PATIENT", "Robert Hale Jr.", "Robert Hale Sr.")])
SAME = [("MRN", "0448-2913", "0448 2913"), ("PHONE", "(419) 555-0182", "419.555.0182"), ("SSN", "912-34-5678", "912345678"),
        ("HEALTH_PLAN", "BHP-77120934", "bhp 77120934"), ("PATIENT", "Maria Gonzalez", "GONZALEZ, Maria"), ("STREET", "12 Elm St.", "12  ELM ST"),
        ("IP", "10.0.0.5", "10.0.0.5.")]


@pytest.fixture(params=["memory", "encrypted"])
def vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
        return
    with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
        yield db


@pytest.mark.parametrize("kind, one, other", APART)
def test_f19_values_a_reader_tells_apart_never_share_a_code(vault, kind, one, other):
    a, b = vault.token_for(kind, one, "d1"), vault.token_for(kind, other, "d2")
    assert a != b
    assert vault.restore(f"{a} is right") == (f"{one} is right", 1, [])
    assert vault.restore(f"{b} is right") == (f"{other} is right", 1, [])
    assert vault.token_for(kind, one, "d3") == a and vault.token_for(kind, other, "d4") == b


@pytest.mark.parametrize("kind, one, other", SAME)
def test_f19_another_way_to_write_one_value_keeps_its_code(vault, kind, one, other):
    assert vault.token_for(kind, one, "d1") == vault.token_for(kind, other, "d2")


def test_f19_two_patients_in_one_table_get_their_own_numbers_back():
    rows = [["MRN", "Plan"]] + [[number, "stable"] for pair in zip(_numbers(20), _numbers(20)) for n in pair for number in (n, "00" + n)]
    checked = run_table(rows)
    restored = checked.restored().splitlines()
    assert [line for line in restored if line.isdigit()] == [row[0] for row in rows[1:]]


# -- a vault of 1.7.1 -------------------------------------------------------------------------------------------------------
def _older(db, kind: str, key: str, code: str, *written: tuple[str, str]) -> str:
    """A code as 1.7.1 kept it: under a key that stood for other values too, used by each (document, value)."""
    token = f"[{kind}-{code}]"
    with db.batch() as raw:
        raw.execute("INSERT INTO tokens (token, category, norm_key, value, created_at, last_used_at) VALUES (?, ?, ?, ?, '2026-12-01', '2026-12-01')",
                    (token, kind, key, next(v for _, v in written if v)))
        raw.executemany("INSERT INTO token_documents (token, doc_id, value, used_at) VALUES (?, ?, ?, ?)",
                        [(token, doc, value, f"2026-12-0{n + 1}") for n, (doc, value) in enumerate(written)])
    return token


@pytest.fixture()
def older(tmp_path):
    path = tmp_path / "older.vault"
    with SqlCipherVault.create(path, KEY, retention_days=365) as db:
        _older(db, "MRN", "12345", "AAAA11", ("a", "0012345"), ("b", "12345"))
        _older(db, "MRN", "77001", "AAAA22", ("a", "077001"))
        _older(db, "MRN", "88001", "AAAA33", ("b", "88001"))
        _older(db, "PATIENT", "maria gonzalez", "AAAA44", ("a", "Maria Gonzalez"), ("b", "Gonzalez, Maria"), ("c", "MARIA GONZALEZ"))
        _older(db, "PATIENT", "john a. smith", "AAAA55", ("a", "John A. Smith"), ("b", "John B. Smith"))
    with SqlCipherVault.open(path, KEY) as db:
        yield db


def test_f19_a_code_that_stands_for_two_numbers_is_reported_unless_the_text_says_which(older):
    shared, of_a, of_b = "[MRN-AAAA11]", "[MRN-AAAA22]", "[MRN-AAAA33]"
    assert older.restore(f"Plan for {shared}.") == (f"Plan for {shared}.", 0, [shared])
    assert older.restore(f"{shared}, {of_a}") == ("0012345, 077001", 2, [])
    assert older.restore(f"{shared}, {of_b}") == ("12345, 88001", 2, [])
    assert older.restore(f"{shared}, {of_a}, {of_b}") == (f"{shared}, 077001, 88001", 2, [shared])        # an answer about both
    john = "[PATIENT-AAAA55]"
    assert older.restore(john) == (john, 0, [john])
    assert older.restore(f"{john} {of_b}")[0] == "John B. Smith 88001"


def test_f19_one_person_written_three_ways_is_no_question(older):
    assert older.restore("[PATIENT-AAAA44]") == ("MARIA GONZALEZ", 1, [])                                  # the latest, as before
    assert older.restore("[PATIENT-AAAA44] [MRN-AAAA22]")[0] == "Maria Gonzalez 077001"


def test_f19_older_codes_go_on_and_new_files_keep_the_numbers_apart(older):
    assert older.token_for("MRN", "0012345", "new-1") == "[MRN-AAAA11]"
    other = older.token_for("MRN", "12345", "new-2")
    assert other != "[MRN-AAAA11]" and older.token_for("MRN", "12-345", "new-3") == other
    assert older.token_for("MRN", "77001", "new-4") != "[MRN-AAAA22]" == older.token_for("MRN", "077001", "new-5")
    assert older.token_for("MRN", "88001", "new-6") == "[MRN-AAAA33]"
    assert older.restore(other)[0] == "12-345" and older.restore("[MRN-AAAA22]")[0] == "077001"


def test_f19_a_file_that_does_not_say_how_it_wrote_a_number_counts_with_the_one_the_code_was_given_for(tmp_path):
    with SqlCipherVault.create(tmp_path / "old.vault", KEY, retention_days=365) as db:
        token = _older(db, "MRN", "12345", "AAAA11", ("a", "0012345"), ("b", "12345"))
        with db.batch() as raw:
            raw.execute("UPDATE token_documents SET value = NULL WHERE doc_id = 'a'")                      # written by 1.3.0
        assert db.restore(token) == (token, 0, [token])


def test_f19_the_codes_of_a_whole_file_say_together_which_number_is_meant(older):
    """A part of the file alone can be read either way; the service asks again once it knows every code (D-56)."""
    for lines, expected in (("[MRN-AAAA11],x\n[MRN-AAAA22],y\n", "0012345,x\n077001,y\n"), ("[MRN-AAAA11],x\n[MRN-AAAA33],y\n", "12345,x\n88001,y\n"),
                            ("[MRN-AAAA11],x\n", "[MRN-AAAA11],x\n")):
        lookup = _StoredCodes(older)
        for token in [line.split(",")[0] for line in lines.splitlines()]:
            lookup(token)                                                                                 # one at a time: nothing is clear
        lookup.settle()
        out, restored, unknown = FileRestore().restore(lines.encode(), "csv", lookup)
        assert out.decode() == expected and restored + len(unknown) == len(lines.splitlines())


# -- pages (F-20) ----------------------------------------------------------------------------------------------------------
def _page(monkeypatch, word: str, held: dict[str, str]) -> tuple[int, list[str], list[str]]:
    """Restores a picture on which OCR reads one word: codes replaced, codes left, codes asked for."""
    monkeypatch.setattr(ocr, "available", lambda: True)
    monkeypatch.setattr(ocr, "read_words", lambda image: [ocr.Word(word, (20, 20, 20 + image.width / 2, 20 + image.height / 2), 90, 1, 1, 1)])
    asked = []

    def lookup(token):
        asked.append(token)
        return held.get(token)
    picture = io.BytesIO()
    Image.new("RGB", (600, 60), "white").save(picture, "PNG")
    _, restored, unknown = FileRestore().restore(picture.getvalue(), "png", lookup)
    return restored, unknown, asked


@pytest.mark.parametrize("word", ["patient-focused", "Patient-driven", "PATIENT-CENTERED", "doctor-patient", "device-related,", "(patient-facing)", "location-based"])
def test_f20_an_ordinary_word_is_no_code_whatever_the_vault_holds(monkeypatch, word):
    kind, _, rest = word.strip("(),").upper().partition("-")
    near = {v for k in range(len(rest)) for v in _look_alikes((rest[:k] + rest[k + 1:]).lower(), 2)} | set(_look_alikes(rest.lower(), 2))
    held = {f"[{kind}-{code}]": "Maria Gonzalez" for code in near if len(code) == 6}
    assert _page(monkeypatch, word, held) == (0, [], [])


def test_f20_a_misread_code_is_taken_only_when_one_held_code_fits(monkeypatch):
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    tried = 0
    while tried < 40:
        read = "".join(RNG.choice(alphabet) for _ in range(6))
        others = [v for v in _look_alikes(read, 2) if v != read]
        if len(others) < 2:
            continue
        tried += 1
        one, two = RNG.sample(others, 2)
        word = f"[PATIENT-{read}]"
        assert _page(monkeypatch, word, {f"[PATIENT-{one}]": "Maria Gonzalez"})[:2] == (1, [])
        assert _page(monkeypatch, word, {f"[PATIENT-{one}]": "Maria Gonzalez", f"[PATIENT-{two}]": "Ivan Petrov"})[:2] == (0, [word])
        blurred = f"[PATIENT-{read.translate(str.maketrans('01', 'OI'))}]"                                # no code has an O or an I
        fits = [v for v in _look_alikes(blurred[9:15], 2)]
        if blurred != word and len(fits) > 1:
            restored, unknown, _ = _page(monkeypatch, blurred, {f"[PATIENT-{code}]": "Ivan Petrov" for code in fits[:2]})
            assert restored == 0 and len(unknown) == 1
        every = {f"[PATIENT-{code}]": "Ivan Petrov" for code in others} | {word: "Maria Gonzalez"}
        assert _page(monkeypatch, word, every)[:2] == (1, [])                                            # read as it was issued


@pytest.mark.parametrize("word", ["**[PATIENT-976RH2]**", "\\[PATIENT-976RH2\\]", "PATIENT-976RH2", "[PATIENT\u2011976RH2],"])
def test_f21_a_code_printed_with_its_markdown_is_restored_or_listed(monkeypatch, word):
    assert _page(monkeypatch, word, {"[PATIENT-976RH2]": "Maria Gonzalez"})[:2] == (1, [])
    assert _page(monkeypatch, word, {})[:2] == (0, ["[PATIENT-976RH2]"])
