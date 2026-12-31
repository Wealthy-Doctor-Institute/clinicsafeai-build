"""Two people are never one code (D-54, D-70, R7.2). A review of 1.7.0 found that the lookup key of a name left out
middle initials, "V" and words that are also a title or a degree: "John A. Smith" and "John B. Smith" shared a code, and
Restore names wrote the wrong person's name. Two codes for one person is a nuisance; one code for two is a wrong name in a
chart, so where a name leaves it open the app keeps them apart. Synthetic names only."""

import itertools
import re

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.groups import group_key
from deid.names import NameIndex, generation, name_key
from deid.vault import InMemoryTokenVault, SqlCipherVault
from deid.vault.tokens import person_key
from documents.csv_adapter import CsvAdapter
from tests.test_name_linking import make_doc, redacted, tokens

KEY = bytes(range(32))

# Each line: people who are not the same, however alike they are written.
APART = [
    ("John A. Smith", "John B. Smith", "John Smith V", "John Smith IV", "John Smith Jr.", "John Smith Sr."),
    ("Smith, John A", "Smith, John B"),
    ("SMITH JOHN A", "SMITH JOHN B"),
    ("J. Robert Smith", "T. Robert Smith"),
    ("Kim Do Nguyen", "Kim Nguyen", "Kim Do", "Kim Le"),
    ("KIM DO", "KIM LE"),
    ("Do, Kim", "Le, Kim", "Do, Minh"),
    ("Don Smith", "Ray Smith"),
    ("Smith, Don", "Smith, Ray"),
    ("Michael Herr", "Michael Lane"),
    ("Md Rahman", "Abdul Rahman"),
    ("Pa Houa Vang", "Houa Vang"),
    ("Vang, Pa", "Vang, Mai"),
    ("Herr, Grace", "Lane, Grace", "Herr Jr., Grace", "Herr, Md Sr."),
    ("Do, Don", "Le, Don"),
    ("Don Van", "Van Hansen"),
    ("Hale Jr., Robert", "Hale, Robert"),
    ("Hale, Robert Jr.", "Hale, Robert"),
    ("Robert Hale Jr., MD", "Robert Hale, MD"),
    ("Anna Hansen", "Anna Hanson"),
    ("John Brown", "John Browne"),
    ("John Adam Smith", "John Brian Smith", "John C. Smith"),
    ("Mary Ann Smith", "Mary Beth Smith", "Mary Smith"),
]
# Each line: one person, written the ways charts write a name.
SAME = [
    ("John A. Smith", "Smith, John A.", "SMITH, JOHN A", "Dr. John A. Smith", "John A Smith, MD", "john a. smith"),
    ("John Smith V", "John Smith, V"),
    ("Robert Hale Jr.", "Hale Jr., Robert", "Hale, Robert Jr.", "Robert Hale, Jr.", "Robert Hale Jr., MD", "Robert Hale Junior"),
    ("Sarah Lee", "Lee, Sarah MD", "Dr. Sarah Lee", "Sarah Lee, M.D.", "Sarah Lee M.D.", "Sarah Lee, DO", "Sarah Lee, D.O.",
     "SARAH LEE DO", "Sarah Lee, Ph.D.", "Sarah Lee, MD, Ph.D."),
    ("Kim Do", "Do, Kim", "Ms. Kim Do", "Do, Kim MD"),
    ("Kim Do Nguyen", "Nguyen, Kim Do", "KIM DO NGUYEN"),
]


@pytest.fixture(params=["memory", "sqlcipher"])
def vault(request, tmp_path):
    if request.param == "memory":
        yield InMemoryTokenVault()
    else:
        with SqlCipherVault.create(tmp_path / "clinic.vault", KEY, retention_days=30) as db:
            yield db


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def sheet(vault, names, job_id="sheet-1", head="patient,mrn"):
    """name -> its code, for a list of patients checked as a CSV file."""
    rows = "".join(f'"{name}",{4482900 + n}\n' for n, name in enumerate(names))
    doc = CsvAdapter().read(f"{head}\n{rows}".encode(), job_id)
    result = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=()).process_document(doc)
    text = {u.unit_id: u.text for u in doc.units}
    return {text[f.unit_id]: f.replacement for f in result.findings if f.category == "PATIENT"}


# -- the key ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("people", APART, ids=lambda p: p[0])
def test_d70_different_people_have_different_keys(people):
    assert len({person_key(p) for p in people}) == len(people), {p: person_key(p) for p in people}
    assert len({group_key("PATIENT", p) for p in people}) == len(people)


@pytest.mark.parametrize("ways", SAME, ids=lambda p: p[0])
def test_d70_one_person_written_many_ways_has_one_key(ways):
    assert len({person_key(w) for w in ways}) == 1 and person_key(ways[0]), {w: person_key(w) for w in ways}


@pytest.mark.parametrize("value,words,gen", [
    ("Kim Do Nguyen", ("kim", "do", "nguyen"), ""), ("Sarah Lee, DO", ("sarah", "lee"), ""), ("Dr. Lee, DO", ("lee",), ""),
    ("DR. LEE DO", ("lee",), ""), ("Lee DO", ("lee",), ""), ("Kim Do", ("kim", "do"), ""), ("Herr Schmidt", ("schmidt",), ""),
    ("Don Carlos Ruiz", ("carlos", "ruiz"), ""), ("don Carlos", ("carlos",), ""), ("Maria do Carmo", ("maria", "do", "carmo"), ""),
    ("John Smith V", ("john", "smith"), "v"), ("Smith, John V", ("john", "smith"), ""), ("John V. Smith", ("john", "smith"), ""),
    ("Dr. V. Smith", ("smith",), ""), ("Lee, PA", ("lee",), ""), ("Dr. Lee, Md", ("lee",), ""), ("Sarah Lee, Md", ("sarah", "lee"), ""), ("Hale III, Robert MD", ("robert", "hale"), "iii"), ("Mary Johnson, RN", ("mary", "johnson"), ""),
    ("NP Jane Smith", ("jane", "smith"), ""), ("Smith, J. R.", ("smith",), ""), ("Mr.", (), ""), ("MD", (), "")])
def test_d70_what_is_a_name_and_what_is_a_title_or_a_degree(value, words, gen):
    assert (name_key(value), generation(value)) == (words, gen)


# -- a list of patients ---------------------------------------------------------------------------------
@pytest.mark.parametrize("people", APART, ids=lambda p: p[0])
def test_d70_each_patient_of_a_list_has_a_code_and_gets_their_own_name_back(vault, people):
    for n, order in enumerate((people, people[::-1])):
        codes = sheet(vault, order, f"sheet-{n}")
        assert len(set(codes.values())) == len(people) == len(codes), codes
        for name, code in codes.items():
            back = vault.restore(f"{code} is stable.")[0].removesuffix(" is stable.")
            assert person_key(back) == person_key(name), (name, back)


def test_d70_a_name_with_and_without_the_initial_are_two_rows_of_a_list(vault):
    assert len(set(sheet(vault, ["John A. Smith", "John B. Smith", "John Smith"]).values())) == 3


@pytest.mark.parametrize("kind", ["xlsx", "docx"])
def test_d70_a_list_over_two_sheets_or_tables_is_one_list(kind, engine):
    """Alike names on another tab of a workbook, or in the next table of a letter, are other people too."""
    from contracts import CanonicalDocument, ContentUnit, Locator
    names = {0: ["Anna Hansen", "John A. Smith"], 1: ["Anna Hanson", "John B. Smith"]}
    units = [ContentUnit(f"t{t}r{r}c{c}", text, Locator("xlsx_cell" if kind == "xlsx" else "docx_part", part=None if kind == "xlsx" else "body",
                                                        table=t, row=r, col=c))
             for t, people in names.items() for r, name in enumerate(["Patient name", *people])
             for c, text in enumerate([name, "Visit" if r == 0 else "Follow-up"])]
    result = engine.process_document(CanonicalDocument("job-list", kind, "0" * 64, units))
    assert len({f.replacement for f in result.findings}) == 4 == len(result.findings), result.redacted_units


def test_d70_one_patient_on_many_rows_keeps_one_code(vault):
    assert len(set(sheet(vault, ["Gonzalez, Maria L.", "Maria L. Gonzalez", "MARIA L GONZALEZ"]).values())) == 1


# -- one note --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("lines", list(itertools.permutations(["Patient: John A. Smith", "Patient name: John Smith", "Mr. Smith is stable."])))
def test_d70_a_note_that_leaves_the_initial_out_still_means_its_one_patient(engine, lines):
    out = redacted(engine.process_document(make_doc(lines)))
    assert "Smith" not in out and len(tokens(out)) == 3 and len(set(tokens(out, "PATIENT"))) == 1, out


def test_d70_a_note_about_two_with_the_same_first_and_last_name_links_the_bare_name_to_neither(engine):
    out = redacted(engine.process_document(make_doc(["Patient: John A. Smith", "Patient: John B. Smith", "Patient: John Smith",
                                                     "Mr. Smith called."])))
    a, b, bare, short = tokens(out)
    assert len({a, b, bare}) == 3 and short not in (a, b)


def test_d70_a_patient_and_a_doctor_who_differ_by_an_initial_stay_two(engine):
    out = redacted(engine.process_document(make_doc(["Patient: John Smith", "Seen by Dr. John A. Smith.", "Mr. Smith is stable."])))
    patient, doctor, short = tokens(out)
    assert patient.startswith("[PATIENT-") and doctor.startswith("[DOCTOR-") and short == patient


def owner(index, value, category="PERSON"):
    key = index.owner(category, value)
    return key and index.resolve(key, category)[1]


def test_d70_an_initial_decides_who_is_meant():
    index = NameIndex()
    for name in ("John A. Smith", "John B. Smith"):
        index.add("PATIENT", name)
    assert owner(index, "Smith, John A") == owner(index, "J. A. Smith") == owner(index, "J.A.S.") == "John A. Smith"
    assert owner(index, "Smith, John B.") == owner(index, "JBS") == "John B. Smith"
    assert owner(index, "John C. Smith") is None and owner(index, "John Smith") is None and owner(index, "J.C.S.") is None
    index = NameIndex()
    index.add("PATIENT", "John Adam Smith")
    assert owner(index, "John A. Smith") == "John Adam Smith" and owner(index, "John B. Smith") is None


def test_d70_a_misspelling_is_nobody_when_two_could_be_meant():
    index = NameIndex()
    for name in ("Maira Gonzales", "Maria L. Gonzalez", "Maria B. Gonzalez"):
        index.add("PATIENT", name)
    assert owner(index, "Maira Gonzales") not in ("Maria L. Gonzalez", "Maria B. Gonzalez")


def test_d70_umlauts_do_not_hide_an_initial():
    index = NameIndex()
    for name in ("Hans Müller", "Hans A. Mueller", "Hans B. Mueller"):
        index.add("PATIENT", name)
    assert len({owner(index, n) for n in ("Hans Müller", "Hans A. Mueller", "Hans B. Mueller")}) == 3


def test_d70_a_spanish_don_is_still_the_patient():
    index = NameIndex()
    index.add("PATIENT", "Carlos Ruiz")
    index.add("PERSON", "Don Carlos")
    assert owner(index, "Don Carlos") == owner(index, "don Carlos") == "Carlos Ruiz"


# -- across files ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("people", APART, ids=lambda p: p[0])
def test_d70_different_people_in_different_files_never_share_a_code(vault, people):
    codes = {p: vault.token_for("PATIENT", p, f"file-{n}") for n, p in enumerate(people)}
    assert len(set(codes.values())) == len(people)
    for name, code in codes.items():
        assert vault.restore(f"{code} is stable.") == (f"{name} is stable.", 1, [])


@pytest.mark.parametrize("ways", SAME, ids=lambda p: p[0])
def test_d54_d70_one_person_in_different_files_keeps_one_code(vault, ways):
    assert len({vault.token_for("PATIENT", w, f"file-{n}") for n, w in enumerate(ways)}) == 1


def test_d70_the_name_given_back_from_a_list_keeps_initial_and_generation(vault):
    codes = sheet(vault, ["Smith, John A.", "Hale, Robert Jr."])
    assert {n: vault.restore(c)[0] for n, c in codes.items()} == {"Smith, John A.": "John A. Smith", "Hale, Robert Jr.": "Robert Hale Jr."}


# -- a vault from before ---------------------------------------------------------------------------------
def test_d70_a_vault_from_before_joins_nobody_new_and_still_gives_back_what_it_gave(tmp_path):
    """1.7.0 stored "john smith" as the key of "John A. Smith". What it issued stays; nobody else is given that code."""
    path = tmp_path / "clinic.vault"
    with SqlCipherVault.create(path, KEY, retention_days=30) as db:
        smith, kim = db.token_for("PATIENT", "John A. Smith", "old-1"), db.token_for("PATIENT", "Kim Do Nguyen", "old-1")
        with db.batch() as raw:                                         # as 1.7.0 wrote it
            raw.execute("UPDATE person_names SET name_key = 'john smith' WHERE written = 'John A. Smith'")
            raw.execute("UPDATE person_names SET name_key = 'kim nguyen' WHERE written = 'Kim Do Nguyen'")
            raw.execute("INSERT INTO token_documents (token, doc_id, value, used_at) SELECT token, 'old-2', 'John B. Smith', used_at "
                        "FROM token_documents WHERE token = ?", (smith,))
    with SqlCipherVault.open(path, KEY) as db:
        assert db.token_for("PATIENT", "Smith, John A.", "new-1") == db.token_for("PATIENT", "John A. Smith", "new-2") == smith
        assert db.token_for("PATIENT", "Nguyen, Kim Do", "new-3") == kim
        others = [db.token_for("PATIENT", n, f"new-{n}") for n in ("John B. Smith", "John Smith", "Kim Nguyen")]
        assert len({smith, kim, *others}) == 5
        assert db.restore(f"{kim}")[0] in ("Kim Do Nguyen", "Nguyen, Kim Do")
        assert re.fullmatch(r"John B. Smith", db.restore(others[0])[0])
