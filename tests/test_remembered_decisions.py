"""Decisions remembered for later files (R2.6, R7.4, D-53, contract 0.12.0, vault schema 3).
Synthetic data only; rules detector."""

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.remember import ordinary_word
from deid.vault import InMemoryTokenVault, SqlCipherVault
from deid.vault.store import SCHEMA_VERSION

KEY = bytes(range(32))
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)


def make_doc(lines: list[str], job_id: str) -> CanonicalDocument:
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units)


@pytest.fixture(params=["memory", "sqlcipher"])
def vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
    else:
        with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
            yield db


def engine_for(vault) -> ClinicPrivacyEngine:
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    load(engine, vault)
    return engine


def load(engine: ClinicPrivacyEngine, vault) -> None:
    """What the service does once per unlocked session and after every change to the lists."""
    lists = vault.word_lists()
    remembered = lists.get("remembered", [])
    always = [(e["text"], e["category"]) for e in lists["always"]]
    always += [(e["text"], e["category"]) for e in remembered if e["action"] == "replace"]
    asked = [e["text"] for e in remembered if e["action"] == "keep"]
    engine.set_word_lists(always, lists["never"], asked=asked)


def asked(doc, result) -> list[str]:
    units = {u.unit_id: u.text for u in doc.units}
    return [units[f.unit_id][f.start:f.end] for f in result.findings if f.status == "review"]


# -- what may be remembered -------------------------------------------------------------------------
def test_d53_show_as_written_is_remembered_for_ordinary_words_only():
    assert ordinary_word("PERSON", "Grace") and ordinary_word("PERSON", "may")
    assert ordinary_word("ORGANIZATION", "Rheumatology") and ordinary_word("PROFESSION", "nurse")
    assert not ordinary_word("PERSON", "alicia")                       # a name
    assert not ordinary_word("PATIENT", "Grace Liu")                   # a person's whole name
    assert not ordinary_word("MRN", "4482913") and not ordinary_word("PHONE", "555-0182")
    assert not ordinary_word("STREET", "Maple Street") and not ordinary_word("CITY", "Toledo")
    assert not ordinary_word("EMAIL", "grace@example.org") and not ordinary_word("DATE", "March")


# -- the vault keeps them -----------------------------------------------------------------------------
def test_d53_a_remembered_entry_is_kept_with_its_source_and_can_be_removed(vault):
    vault.set_word_lists({"always": [{"text": "Larkspur Wing", "category": "LOCATION"}], "never": ["seropositive"]})
    vault.remember("alicia", "PERSON", "replace", "note-1")
    vault.remember("Grace", None, "keep", "note-1")
    lists = vault.word_lists()
    assert lists["always"] == [{"text": "Larkspur Wing", "category": "LOCATION"}] and lists["never"] == ["seropositive"]
    assert sorted((e["text"], e["category"], e["action"]) for e in lists["remembered"]) == [
        ("Grace", None, "keep"), ("alicia", "PERSON", "replace")]
    vault.set_word_lists({**lists, "remembered": [e for e in lists["remembered"] if e["action"] == "keep"]})
    assert [e["text"] for e in vault.word_lists()["remembered"]] == ["Grace"]
    vault.set_word_lists({"always": [], "never": []})                  # no "remembered": nothing remembered changes
    assert [e["text"] for e in vault.word_lists()["remembered"]] == ["Grace"]


def test_d53_the_latest_decision_about_a_word_wins(vault):
    vault.remember("Grace", None, "keep", "note-1")
    vault.remember("grace", "PERSON", "replace", "note-2")
    assert [(e["action"], e["category"]) for e in vault.word_lists()["remembered"]] == [("replace", "PERSON")]


def test_d53_remembered_entries_survive_closing_and_opening_the_vault(tmp_path):
    path = tmp_path / "clinic.vault"
    with SqlCipherVault.create(path, KEY, retention_days=30) as db:
        db.remember("alicia", "PERSON", "replace", "note-1")
    with SqlCipherVault.open(path, KEY) as db:
        assert [e["text"] for e in db.word_lists()["remembered"]] == ["alicia"]


def test_r7_4_d53_deleting_a_patient_removes_what_their_files_taught(tmp_path):
    with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
        patient = db.token_for("PATIENT", "Maria Gonzalez", "note-1")
        db.token_for("PATIENT", "John Smith", "note-2")
        db.remember("alicia", "PERSON", "replace", "note-1")
        db.remember("Rheumatology", None, "keep", "note-2")
        db.delete_patient(patient)
        assert [e["text"] for e in db.word_lists()["remembered"]] == ["Rheumatology"]


def test_r7_4_d53_retention_removes_entries_unused_for_the_retention_period(tmp_path):
    with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
        db.remember("alicia", "PERSON", "replace", "note-1", now=NOW - timedelta(days=40))
        db.remember("grace", "PERSON", "replace", "note-2", now=NOW - timedelta(days=40))
        db.touch_remembered([("grace", "replace")], now=NOW - timedelta(days=2))
        db.purge(now=NOW)
        assert [e["text"] for e in db.word_lists()["remembered"]] == ["grace"]


def test_d53_a_schema_2_vault_opens_with_its_lists_in_the_table(tmp_path):
    path = tmp_path / "clinic.vault"
    lists = {"always": [{"text": "Larkspur Wing", "category": "LOCATION"}], "never": ["seropositive"]}
    with SqlCipherVault.create(path, KEY, retention_days=30) as db:
        with db.batch() as raw:                                         # the 1.3.1 layout: lists as one JSON value
            raw.execute("DROP TABLE remembered")
            raw.execute("INSERT INTO meta (name, value) VALUES ('word_lists', ?)",
                        ('{"always": [{"text": "Larkspur Wing", "category": "LOCATION"}], "never": ["seropositive"]}',))
            raw.execute("UPDATE meta SET value = '2' WHERE name = 'schema_version'")
    with SqlCipherVault.open(path, KEY) as db:
        assert db._meta("schema_version") == str(SCHEMA_VERSION)
        assert db._meta("word_lists") is None
        got = db.word_lists()
        assert {k: got[k] for k in ("always", "never")} == lists and got["remembered"] == []


# -- later files ---------------------------------------------------------------------------------------
LINES = ["Patient: Maria Gonzalez  MRN: 4482913", "Spoke with her daughter alicia about meds.",
         "Met with nurse grace about the plan."]


def test_r2_6_d53_a_value_hidden_and_remembered_in_one_file_is_not_asked_in_the_next(vault):
    first = make_doc(LINES, "note-1")
    engine = engine_for(vault)
    result = engine.process_document(first)
    assert asked(first, result) == ["alicia", "grace"]
    vault.remember("alicia", "PERSON", "replace", "note-1")
    load(engine, vault)
    second = make_doc(["Patient: John Smith  MRN: 5512345", "Her daughter alicia drove her in.",
                       "Met with nurse grace again."], "note-2")
    later = engine.process_document(second)
    assert asked(second, later) == ["grace"]
    assert "alicia" not in "\n".join(later.redacted_units.values())
    vault.set_word_lists({**vault.word_lists(), "remembered": []})     # removed in Settings: asked again
    load(engine, vault)
    third = make_doc([u.text for u in second.units], "note-3")
    assert asked(third, engine.process_document(third)) == ["alicia", "grace"]


def test_d53_a_word_shown_as_written_and_remembered_is_not_asked_again(vault):
    engine = engine_for(vault)
    vault.remember("grace", None, "keep", "note-1")
    load(engine, vault)
    doc = make_doc(LINES, "note-2")
    result = engine.process_document(doc)
    assert asked(doc, result) == ["alicia"]
    assert "nurse grace" in "\n".join(result.redacted_units.values())
    kept = next(f for f in result.findings if f.status == "kept_by_user")
    assert kept.review_reason == "remembered"


def test_d49_d53_may_remembered_as_a_word_is_still_replaced_where_it_is_a_person(vault):
    engine = engine_for(vault)
    vault.remember("May", None, "keep", "note-1")
    load(engine, vault)
    doc = make_doc(["Patient: May Lindqvist  MRN: 4482913", "May called back about her refill.",
                    "Follow up in May.", "May need labs sooner; she may call again."], "note-2")
    shared = "\n".join(engine.process_document(doc).redacted_units.values())
    assert "Lindqvist" not in shared and "May called" not in shared       # the person: replaced
    assert "in May" not in shared                                          # a month is part of a date (Safe Harbor)
    assert "May need labs sooner; she may call again." in shared           # the word: as written


def test_d53_a_remembered_word_inside_a_detected_name_is_still_replaced(vault):
    engine = engine_for(vault)
    vault.remember("Grace", None, "keep", "note-1")
    load(engine, vault)
    doc = make_doc(["Patient: Grace Liu  MRN: 4482913", "Grace Liu reports less pain."], "note-2")
    shared = "\n".join(engine.process_document(doc).redacted_units.values())
    assert "Grace" not in shared and "Liu" not in shared


def test_d53_the_engine_reports_which_remembered_entries_a_file_used(vault):
    engine = engine_for(vault)
    vault.remember("alicia", "PERSON", "replace", "note-1")
    vault.remember("grace", None, "keep", "note-1")
    load(engine, vault)
    doc = make_doc(LINES, "note-2")
    engine.process_document(doc)
    assert sorted(engine.list_hits("note-2")) == [("alicia", "replace"), ("grace", "keep")]
