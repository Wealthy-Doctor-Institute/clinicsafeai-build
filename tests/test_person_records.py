"""One record per person, one code per person and role, across files (R7.2, SEC-5, D-54, contract 0.13.0,
vault schema 4). The sheet of 2026-12-20 (plan section 8) is the fixture. Synthetic data only; rules detector."""

import random
from datetime import datetime, timezone

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault, SqlCipherVault
from deid.vault.store import SCHEMA_VERSION
from deid.vault.tokens import TOKEN_RE, person_key
from documents.csv_adapter import CsvAdapter

KEY = bytes(range(32))
NOW = datetime(2026, 12, 20, 15, 0, tzinfo=timezone.utc)
HEAD = "patient,mrn,physician,attending,signed_by\n"


@pytest.fixture(params=["memory", "sqlcipher"])
def vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
    else:
        with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
            yield db


def check(vault, csv: str, job_id: str):
    """(document, result) of one CSV file checked with the rules engine."""
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    doc = CsvAdapter().read(csv.encode(), job_id)
    return doc, engine.process_document(doc)


def codes(doc, result, *roles: str) -> dict[str, set[str]]:
    """Code by written value, for items of the given roles."""
    text = {u.unit_id: u.text for u in doc.units}
    out: dict[str, set[str]] = {}
    for f in result.findings:
        if f.category in roles:
            out.setdefault(text[f.unit_id][f.start:f.end], set()).add(f.replacement)
    return out


def all_codes(doc, result, *roles: str) -> set[str]:
    return {c for found in codes(doc, result, *roles).values() for c in found}


# -- the key ------------------------------------------------------------------------------------------
def test_d54_a_person_key_ignores_order_titles_credentials_accents_and_case():
    assert person_key("Lee, Sarah MD") == person_key("Dr. Sarah Lee") == person_key("SARAH LEE") == "sarah lee"
    assert person_key("José Núñez") == person_key("Jose Nunez")
    assert person_key("Robert Hale Jr.") != person_key("Robert Hale Sr.") != person_key("Robert Hale")
    assert person_key("S. Lee") is None and person_key("Lee") is None and person_key("SL") is None


# -- one file ----------------------------------------------------------------------------------------
def test_d16_one_file_three_physician_columns_one_code(vault):
    doc, result = check(vault, HEAD + 'Maria Gonzalez,4482913,Dr. Sarah Lee,Sarah Lee MD,"Lee, Sarah"\n', "note-1")
    assert len(all_codes(doc, result, "DOCTOR")) == 1


def test_d54_one_name_as_patient_and_physician_gives_two_codes_not_three(vault):
    doc, result = check(vault, HEAD + 'Sarah Lee,4400001,Dr. Sarah Lee,Sarah Lee MD,"Lee, Sarah"\n', "note-1")
    patient, doctor = all_codes(doc, result, "PATIENT"), all_codes(doc, result, "DOCTOR")
    assert len(patient) == 1 and len(doctor) == 1 and patient != doctor
    doc, result = check(vault, "physician,patient,attending\nDr. Sarah Lee,Sarah Lee,Sarah Lee MD\n", "note-2")
    assert len(all_codes(doc, result, "DOCTOR")) == 1 and all_codes(doc, result, "DOCTOR") == doctor


def test_d54_the_name_linker_keeps_one_person_s_two_roles_apart_and_links_each(vault):
    # The linker kept one role per name, so a doctor's short form ("Dr. Lee") found no owner when
    # the same name was also the patient, and got a code of its own.
    doc, result = check(vault, "patient,mrn,physician,signed_by\nSarah Lee,4400001,Dr. Sarah Lee,Dr. Lee\n", "note-1")
    assert len(all_codes(doc, result, "DOCTOR")) == 1 and len(all_codes(doc, result, "PATIENT")) == 1


# -- across files --------------------------------------------------------------------------------------
def test_d54_the_same_physician_written_two_ways_in_two_files_gets_one_code(vault):
    first_doc, first = check(vault, HEAD + 'Maria Gonzalez,4482913,Dr. Sarah Lee,Sarah Lee MD,"Lee, Sarah"\n', "note-1")
    second_doc, second = check(vault, "patient,mrn,physician\nJohn Smith,5512345,\"Lee, Sarah MD\"\n", "note-2")
    assert all_codes(second_doc, second, "DOCTOR") == all_codes(first_doc, first, "DOCTOR")
    third_doc, third = check(vault, "patient,mrn,physician\nAna Ruiz,6603318,Sarah Lee\n", "note-3")
    assert all_codes(third_doc, third, "DOCTOR") == all_codes(first_doc, first, "DOCTOR")
    assert vault.joined_in("note-2") == 1 and vault.joined_in("note-1") == 0


def test_d54_initials_alone_do_not_join_across_files(vault):
    first_doc, first = check(vault, "patient,mrn,physician\nMaria Gonzalez,4482913,Dr. Sarah Lee\n", "note-1")
    second_doc, second = check(vault, "patient,mrn,physician\nJohn Smith,5512345,Dr. S. Lee\n", "note-2")
    assert all_codes(second_doc, second, "DOCTOR").isdisjoint(all_codes(first_doc, first, "DOCTOR"))


def test_d17_d54_two_patients_with_one_name_share_a_code_and_the_vault_says_so(vault):
    # Decision (D-54, plan section 5): merged by default, and the report says a name was matched.
    first_doc, first = check(vault, "patient,mrn\nMaria Gonzalez,4482913\n", "note-1")
    second_doc, second = check(vault, "patient,mrn\n\"Gonzalez, Maria\",9921357\n", "note-2")
    assert all_codes(first_doc, first, "PATIENT") == all_codes(second_doc, second, "PATIENT")
    assert vault.joined_in("note-2") == 1


def test_sec5_d54_codes_stay_random_and_restore_each_file_s_own_spelling(vault):
    a = vault.token_for("DOCTOR", "Dr. Sarah Lee", "note-1")
    b = vault.token_for("DOCTOR", "Lee, Sarah MD", "note-2")
    assert a == b and TOKEN_RE.fullmatch(a) and "LEE" not in a.upper()[1:-1].replace("DOCTOR", "")
    assert vault.restore(f"Seen by {a}.")[0] == "Seen by Lee, Sarah MD."            # the latest file's spelling
    assert vault.token_for("PATIENT", "Sarah Lee", "note-3") != a                    # another role, another code


def test_d54_restore_names_gives_back_each_file_s_own_spelling_at_every_place(vault):
    spellings = {"Sarah Lee": ["Dr. Sarah Lee", "Sarah Lee MD", "Lee, Sarah", "SARAH LEE"],
                 "Omar Haddad": ["Dr. Omar Haddad", "Haddad, Omar", "Omar Haddad MD"]}
    rng = random.Random(20261220)
    for n in range(12):
        written = {person: rng.choice(forms) for person, forms in spellings.items()}
        coded = {person: vault.token_for("DOCTOR", form, f"note-{n}") for person, form in written.items()}
        text = f"Seen by {coded['Sarah Lee']} with {coded['Omar Haddad']}; {coded['Sarah Lee']} signed."
        expected = f"Seen by {written['Sarah Lee']} with {written['Omar Haddad']}; {written['Sarah Lee']} signed."
        assert vault.restore(text) == (expected, 3, [])
    assert len({vault.token_for("DOCTOR", form, "note-x") for form in spellings["Sarah Lee"]}) == 1


# -- the vault file -----------------------------------------------------------------------------------
def test_r7_4_d54_deleting_a_patient_removes_the_person_their_spellings_and_every_code(tmp_path):
    with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
        patient = db.token_for("PATIENT", "Maria Gonzalez", "note-1")
        db.token_for("PATIENT", "Gonzalez, Maria", "note-2")
        other = db.token_for("PATIENT", "John Smith", "note-3")
        db.delete_patient(patient)
        assert db.restore(patient) == (patient, 0, [patient])
        with db.batch() as raw:
            assert raw.execute("SELECT count(*) FROM persons").fetchone()[0] == 1
            assert raw.execute("SELECT count(*) FROM person_names WHERE name_key = 'maria gonzalez'").fetchone()[0] == 0
        assert db.token_for("PATIENT", "Maria Gonzalez", "note-4") != patient     # a new person now
        assert db.restore(other) == ("John Smith", 1, [])


def test_d54_a_schema_3_vault_opens_with_a_person_for_each_name_code_and_old_codes_still_restore(tmp_path):
    path = tmp_path / "clinic.vault"
    with SqlCipherVault.create(path, KEY, retention_days=30) as db:
        doctor = db.token_for("DOCTOR", "Dr. Sarah Lee", "note-1")
        mrn = db.token_for("MRN", "4482913", "note-1")
        with db.batch() as raw:                                           # the 1.4.0 layout: no persons
            raw.execute("DROP INDEX tokens_person")
            raw.execute("DROP TABLE person_names")
            raw.execute("DROP TABLE persons")
            raw.execute("ALTER TABLE tokens DROP COLUMN person_id")
            raw.execute("UPDATE meta SET value = '3' WHERE name = 'schema_version'")
    with SqlCipherVault.open(path, KEY) as db:
        assert db._meta("schema_version") == str(SCHEMA_VERSION) == "4"
        with db.batch() as raw:
            assert raw.execute("SELECT count(*) FROM persons").fetchone()[0] == 1
            assert raw.execute("SELECT person_id FROM tokens WHERE token = ?", (mrn,)).fetchone()[0] is None
        assert db.restore(f"{doctor} {mrn}") == ("Dr. Sarah Lee 4482913", 2, [])
        assert db.token_for("DOCTOR", "Lee, Sarah MD", "note-2") == doctor         # the oldest code for the role


def test_d54_the_report_says_when_names_were_joined_across_files(tmp_path):
    from tests.test_report import processed, report
    from tests.test_report import BENCH
    import json
    (tmp_path / "1.1.0.json").write_text(json.dumps(BENCH), encoding="utf-8")
    _, doc, result = processed()
    assert "names_joined_across_files" not in report(doc, result, tmp_path)["rules_applied"]
    assert "names_joined_across_files" in report(doc, result, tmp_path, joined=2)["rules_applied"]
