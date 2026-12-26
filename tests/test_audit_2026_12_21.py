"""Faults found in the audit of 2026-12-21, engine and vault side (D-56). Synthetic data only; rules detector."""

import hashlib
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.recognizers import field_hits
from deid.vault import InMemoryTokenVault, SqlCipherVault
from deid.vault.tokens import normalize_value
from deid.wordlists import AlwaysWords
from documents.csv_adapter import CsvAdapter
from documents.json_adapter import JsonAdapter
from documents.xlsx_adapter import XlsxAdapter
from tests.fixtures.synthetic.generate import _xl_cell, _xl_sheet, build_xlsx

KEY = bytes(range(32))
NOW = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
PEOPLE = [{"patientName": "Hope Turner", "mrn": 4482913}, {"patientName": "will baker", "mrn": 5519027}]


def rules_engine(vault=None, **options) -> ClinicPrivacyEngine:
    return ClinicPrivacyEngine(vault=vault or InMemoryTokenVault(), engines=("rules",), verify_engines=(), **options)


def text_doc(lines: list[str], job_id: str = "job") -> CanonicalDocument:
    units = [ContentUnit(f"u{i:05d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units)


@pytest.fixture()
def vault(tmp_path):
    with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
        yield db


@pytest.fixture(params=["memory", "sqlcipher"])
def any_vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
    else:
        with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
            yield db


# -- a name field in a JSON file, wherever the record stands (R2.2, D-49) --------------------------
def shared_json(value) -> str:
    doc = JsonAdapter().read(json.dumps(value).encode(), "job")
    return "\n".join(rules_engine().process_document(doc).redacted_units.values())


@pytest.mark.parametrize("wrap", [
    lambda people: people,                                              # the usual export: a list of records
    lambda people: [people],
    lambda people: {"patients": people},
    lambda people: people[0],
], ids=["list", "list of lists", "named list", "one record"])
def test_r2_2_a_name_field_is_replaced_wherever_the_record_stands(wrap):
    shared = shared_json(wrap(PEOPLE))
    assert "Turner" not in shared and "4482913" not in shared


def test_r2_2_a_lower_case_name_that_is_a_word_is_replaced_in_a_list():
    assert "will" not in shared_json(PEOPLE)


def test_r2_2_a_name_field_is_replaced_at_the_end_of_a_long_path():
    contact = {"name": {"family": "Turner", "given": ["Hope", "may"]}}
    bundle = {"entry": [{"resource": {"contained": [{"generalPractitioner": [{"contact": [contact]}]}]}}]}
    shared = shared_json(bundle)
    for name in ("Turner", "Hope", "may"):
        assert name not in shared


def test_sec10_the_field_rule_stays_fast_on_a_hostile_line():
    began = time.perf_counter()
    for line in ("a/b" * 100_000, "x/" * 100_000 + "y: z", "[1]" * 100_000, "a b" * 100_000, "\t[1]/a" * 50_000):
        field_hits(line)
    assert time.perf_counter() - began < 5


# -- the time limit of a file (R4.6) ----------------------------------------------------------------
def test_r4_6_a_long_file_gets_more_time_than_a_short_one():
    engine = rules_engine(timeout_s=120.0)
    page = text_doc(["Seen today for follow-up. " * 100])
    book = text_doc(["Seen today for follow-up. " * 100] * 100)
    assert engine.time_limit(page) == 120.0
    assert engine.time_limit(book) >= 50 * engine.time_limit(page)


def test_r4_6_the_limit_still_blocks_a_file_and_can_be_turned_off():
    assert rules_engine(timeout_s=0).process_document(text_doc(["Seen today."])).gate == "BLOCK"
    assert rules_engine(timeout_s=None).time_limit(text_doc(["Seen today."])) is None


# -- words that are always replaced (D-47) ----------------------------------------------------------
QUEUE = ("Patient name,Queue,Weight (kg),Notes\nMaria Gonzalez,Bluebird,70,ok\n"
         "Noah Kim,Oakmont,81 Bluebird,seen\nAisha Rahman,Bluebird,66,ok\n")


def test_d47_an_always_word_is_replaced_in_every_column_of_a_table():
    engine = rules_engine()
    assert "Bluebird" in "\n".join(engine.process_document(CsvAdapter().read(QUEUE.encode(), "a")).redacted_units.values())
    engine.set_word_lists([("Bluebird", "ORGANIZATION")], [])
    result = engine.process_document(CsvAdapter().read(QUEUE.encode(), "b"))
    shared = "\n".join(result.redacted_units.values())
    assert "Bluebird" not in shared and "Oakmont" in shared and shared.count("[ORGANIZATION-") == 3
    assert engine.list_hits("b") == {("bluebird", "replace")}


def test_d53_a_list_of_thousands_costs_a_cell_no_more_than_a_short_one():
    words = AlwaysWords([(f"Remembered{n} Person{n}", "PERSON") for n in range(5000)] + [("Bluebird", "ORGANIZATION")])
    began = time.perf_counter()
    found = [words.in_text(f"note {n} about the plan at bluebird") for n in range(30_000)]
    assert time.perf_counter() - began < 3
    assert {key for entries in found for _, _, key in entries} == {"bluebird"}


# -- wide sheets (R3.4) -----------------------------------------------------------------------------
def test_r3_4_a_wide_sheet_is_read_in_a_moment():
    letters = columns(600)
    sheet = _xl_sheet([(r, [_xl_cell(f"{c}{r}", f"v{r}") for c in letters], False) for r in range(1, 301)])
    began = time.perf_counter()
    doc = XlsxAdapter().read(build_xlsx([("One", sheet, False)]), "job")
    assert not doc.unsupported and sum(u.locator.kind == "xlsx_cell" for u in doc.units) == 180_000
    assert time.perf_counter() - began < 12


def columns(count: int) -> list[str]:
    """The first `count` column letters: A, B, ..., Z, AA, ..."""
    out = []
    for n in range(1, count + 1):
        letters = ""
        while n:
            n, rest = divmod(n - 1, 26)
            letters = chr(65 + rest) + letters
        out.append(letters)
    return out


# -- a remembered decision taken back (D-53) ---------------------------------------------------------
def test_d53_forgetting_removes_only_what_this_file_taught(any_vault):
    any_vault.remember("grace", None, "keep", "earlier")
    any_vault.remember("alicia", "PERSON", "replace", "this")
    any_vault.forget_remembered("Alicia", "replace", "this")
    any_vault.forget_remembered("grace", "keep", "this")                   # taught by the earlier file: stays
    assert [e["text"] for e in any_vault.word_lists()["remembered"]] == ["grace"]


def test_d53_forgetting_leaves_the_list_made_in_settings(any_vault):
    any_vault.set_word_lists({"always": [{"text": "Bluebird", "category": "ORGANIZATION"}], "never": ["Baker"]})
    any_vault.forget_remembered("bluebird", "replace", "this")
    lists = any_vault.word_lists()
    assert lists["always"] == [{"text": "Bluebird", "category": "ORGANIZATION"}] and lists["never"] == ["Baker"]


# -- one code per person in a vault from before 1.5.0 (D-54) -----------------------------------------
def older_codes(vault, *codes: tuple[str, str, str]) -> None:
    """Codes as a version before 1.5.0 kept them: one per spelling, then brought up to this version."""
    with vault.batch() as db:
        for n, (token, category, value) in enumerate(codes):
            stamp = (NOW - timedelta(days=9 - n)).isoformat()
            db.execute("INSERT INTO tokens (token, category, norm_key, value, created_at, last_used_at) "
                       "VALUES (?, ?, ?, ?, ?, ?)", (token, category, normalize_value(category, value), value, stamp, stamp))
        vault._upgrade(3)


def test_r7_2_d54_a_person_with_two_older_codes_gets_the_oldest_in_new_files(vault):
    older_codes(vault, ("[DOCTOR-AAAAAA]", "DOCTOR", "Sarah Lee"), ("[DOCTOR-BBBBBB]", "DOCTOR", "Lee, Sarah MD"))
    assert vault.token_for("DOCTOR", "Dr. Sarah Lee", "new-1", now=NOW) == "[DOCTOR-AAAAAA]"
    assert vault.token_for("DOCTOR", "Lee, Sarah MD", "new-2", now=NOW) == "[DOCTOR-AAAAAA]"


def test_r7_2_d54_an_older_code_still_restores(vault):
    older_codes(vault, ("[DOCTOR-AAAAAA]", "DOCTOR", "Sarah Lee"), ("[DOCTOR-BBBBBB]", "DOCTOR", "Lee, Sarah MD"))
    vault.token_for("DOCTOR", "Lee, Sarah MD", "new", now=NOW)
    assert vault.restore("[DOCTOR-BBBBBB]", now=NOW)[0] == "Lee, Sarah MD"


# -- one patient's records deleted (R7.4) -------------------------------------------------------------
def test_r7_4_deleting_a_patient_forgets_the_name_other_files_taught(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "file-a", now=NOW)
    vault.token_for("MRN", "4482913", "file-a", now=NOW)
    vault.remember("maria gonzalez", "PERSON", "replace", "file-b", now=NOW)
    vault.remember("Gonzalez", "PERSON", "replace", "file-c", now=NOW)
    vault.remember("4482913", "MRN", "replace", "file-d", now=NOW)
    vault.remember("noah", "PERSON", "replace", "file-b", now=NOW)
    vault.remember("grace", None, "keep", "file-b", now=NOW)
    vault.set_word_lists({"always": [{"text": "Maria Gonzalez", "category": "PATIENT"},
                                     {"text": "Gonzalez", "category": "DOCTOR"}], "never": []})
    vault.delete_patient(token)
    lists = vault.word_lists()
    assert [e["text"] for e in lists["remembered"]] == ["noah", "grace"]
    assert lists["always"] == [{"text": "Gonzalez", "category": "DOCTOR"}]     # another person's, typed by hand


# -- a word marked everywhere, and taken back (R2.7, D-46) ---------------------------------------------
def sheet_of(rows: int) -> CanonicalDocument:
    body = "".join(f"Maria Gonzalez{n},{4482913 + n},assigned to zorblat for review\n" for n in range(rows))
    return CsvAdapter().read(f"Patient name,MRN,Notes\n{body}".encode(), "job")


def places(doc: CanonicalDocument, word: str) -> list[tuple[str, int, int]]:
    return [(u.unit_id, u.text.index(word), u.text.index(word) + len(word)) for u in doc.units if word in u.text]


def test_r2_7_marking_a_word_in_thousands_of_places_is_one_step():
    engine, doc = rules_engine(), sheet_of(3000)
    result = engine.process_document(doc)
    began = time.perf_counter()
    marked = engine.add_findings(doc, result, places(doc, "zorblat"), "PERSON")
    taken_back = engine.apply_decision(marked, next(f.finding_id for f in marked.findings
                                                    if f.status == "added_by_user"), "undo", "same")
    assert time.perf_counter() - began < 20
    assert not any("zorblat" in text for text in marked.redacted_units.values())
    assert taken_back.redacted_units == result.redacted_units


def test_r2_7_taking_back_one_place_leaves_the_others():
    engine, doc = rules_engine(), sheet_of(3)
    marked = engine.add_findings(doc, engine.process_document(doc), places(doc, "zorblat"), "ORGANIZATION")
    one = next(f.finding_id for f in marked.findings if f.status == "added_by_user")
    assert sum("zorblat" in t for t in engine.apply_decision(marked, one, "undo").redacted_units.values()) == 1


def test_r2_7_a_bad_place_marks_nothing():
    engine, doc = rules_engine(), sheet_of(2)
    result = engine.process_document(doc)
    with pytest.raises(ValueError):
        engine.add_findings(doc, result, [*places(doc, "zorblat"), ("no-such-unit", 0, 3)], "PERSON")
    with pytest.raises(ValueError):
        engine.add_findings(doc, result, [], "PERSON")


def test_d47_a_coarser_column_of_any_length_is_taken_back_in_one_step():
    rows = "".join(f"{4482913 + n},{30 + n % 50},F,43604,Gout\n" for n in range(400))
    engine = rules_engine()
    doc = CsvAdapter().read(f"MRN,Age,Sex,ZIP,Diagnosis\n{rows}".encode(), "job")
    result = engine.process_document(doc)
    bands = engine.coarsen_column(doc, result, 0, 1, "age_band")
    one = next(f.finding_id for f in bands.findings if f.category == "WORDING")
    assert bands.redacted_units != result.redacted_units
    assert engine.apply_decision(bands, one, "undo", "same").redacted_units == result.redacted_units


def test_r7_4_deleting_a_patient_leaves_the_clinic_s_own_list(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "file-a", now=NOW)
    vault.token_for("DOCTOR", "Dr. Ana Ruiz", "file-a", now=NOW)           # her code is in this patient's file only
    vault.token_for("ORGANIZATION", "Bluebird", "file-a", now=NOW)
    always = [{"text": "Dr. Ana Ruiz", "category": "DOCTOR"}, {"text": "Bluebird", "category": "ORGANIZATION"}]
    vault.set_word_lists({"always": always, "never": []})
    vault.delete_patient(token)
    assert vault.word_lists()["always"] == always
