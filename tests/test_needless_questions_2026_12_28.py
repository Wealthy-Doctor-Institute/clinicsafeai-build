"""Questions nobody should be asked (R4.2, D-45, D-66), found on 2026-12-28 while a rheumatology workbook was photographed with
the real models: "DAS28" over a column was held as a health plan number, and the name of the program that had written the file
as a web address. The models' findings are injected. Synthetic data only."""
import io
import zipfile

import pytest

from contracts import ContentUnit, Locator
from contracts.tables import clinical_header, header_category, known_header
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.test_review_2026_12_08 import inject, tokens
from tests.test_tables_2026_12_09 import doc_of, docx_table, shared, sheet

VISITS = [["Patient", "MRN", "DAS28", "CRP mg/L", "HAQ-DI", "Weight (kg)", "Note"],
          ["Maria Gonzalez", "4482913", "3.1", "26.9", "0.75", "71", "Stiff for 20 min"],
          ["Ernest Bell", "4473780", "2.4", "<1", "1.25", "88", "No flare"]]


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


@pytest.mark.parametrize("header", ["DAS28", "DAS28-CRP", "das28 esr", "CDAI", "HAQ-DI", "CRP", "CRP mg/L", "CRP (mg/L)", "ESR [mm/h]", "HbA1c %",
                                    "eGFR", "Hgb g/dL", "PHQ-9", "GAD-7", "MoCA", "LVEF (%)", "Tender joints", "Weight (kg)", "WBC", "WBC 10^3/uL", "Vit D ng/mL", "Copay", "Balance"])
def test_r4_2_a_score_or_lab_value_names_a_clinical_column(header):
    assert clinical_header(header) and known_header(header) and header_category(header) is None


@pytest.mark.parametrize("header", ["Patient", "Name", "Maria Gonzalez", "Plan", "Plan ID", "Member C", "Unit", "ID", "mg/L", "Crp Gonzalez", "Anna", "Hb Smith", "Visit", "Date of last visit",
                                    "Days", "Days since visit", "Seen since", "Account balance number", "Birth day", "Day of birth"])
def test_r4_2_other_headers_are_judged_as_before(header):
    assert not clinical_header(header) or header == "Unit"


@pytest.mark.parametrize("table", [sheet, docx_table])
def test_r4_2_nobody_is_asked_about_the_name_of_a_score(engine, monkeypatch, table):
    inject(engine, monkeypatch, review=[("DAS28", "HEALTH_PLAN", "near_miss"), ("HAQ-DI", "ID", "near_miss"), ("CRP mg/L", "ORGANIZATION", "near_miss"),
                                        ("26.9", "ZIP", "near_miss")], spans=[("0.75", "ZIP", 0.8)])
    result = engine.process_document(doc_of(table(VISITS), source="xlsx" if table is sheet else "docx"))
    unit = "s0r{}c{}" if table is sheet else "t0r{}c{}"
    assert not [f for f in result.findings if f.status == "review"]
    assert [shared(result, unit.format(r, c)) for r in (0, 1) for c in (2, 3, 4)] == ["DAS28", "CRP mg/L", "HAQ-DI", "3.1", "26.9", "0.75"]
    assert tokens(shared(result, unit.format(1, 0)), "PATIENT") and tokens(shared(result, unit.format(1, 1)), "MRN")


def test_r4_2_an_identifier_under_the_name_of_a_score_is_still_found(engine):
    rows = [["Patient", "DAS28"], ["Maria Gonzalez", "call (419) 555-0182"], ["Ernest Bell", "MRN 4473780"]]
    result = engine.process_document(doc_of(sheet(rows), source="xlsx"))
    assert tokens(shared(result, "s0r1c1"), "PHONE") and "4473780" not in shared(result, "s0r2c1")


def test_r4_2_days_since_a_visit_give_its_date_back_and_stay_hidden(engine):
    """Kept on purpose (deid/columns.py): whoever knows when the file was made can count back to the day."""
    rows = [["Patient", "Days since visit"], ["Maria Gonzalez", "214"], ["Ernest Bell", "9"], ["Hana Sato", "45"]]
    result = engine.process_document(doc_of(sheet(rows), source="xlsx"))
    assert [shared(result, f"s0r{r}c1") for r in (1, 2, 3)] == ["[DATE]"] * 3


@pytest.mark.parametrize("header", ["Last visit", "First visit", "Last seen", "Last infusion", "First dose", "Last DAS28", "Last refill", "Last contact",
                                    "lastVisitDate", "Preferred pharmacy phone type", "First treatment"])
def test_r4_2_last_and_first_are_no_part_of_a_name_before_another_word(engine, header):
    rows = [["Patient", header], ["Maria Gonzalez", "03/14/2026"], ["Ernest Bell", "11/18/2026"]]
    result = engine.process_document(doc_of(sheet(rows), source="xlsx"))
    assert [shared(result, f"s0r{r}c1") for r in (1, 2)] == ["2026", "2026"]
    text = engine.process_document(doc_of([ContentUnit("u", f"{header}: 03/14/2026", Locator("text", paragraph=0))], source="txt", job_id="job-line"))
    assert shared(text, "u") == f"{header}: 2026"


@pytest.mark.parametrize("header", ["Last", "First", "Last, First", "First MI Last", "Last name", "Patient last", "pt_first_nm", "Last or maiden name",
                                    "First guest", "Last 4"])
def test_r4_2_a_part_of_a_name_over_names_is_one_as_before(engine, header):
    values = ["Gonzalez", "Bell", "Haddad"] if header != "Last 4" else ["4482", "1909", "7731"]
    rows = [["MRN", header]] + [[f"44{n}2913", v] for n, v in enumerate(values)]
    result = engine.process_document(doc_of(sheet(rows), source="xlsx"))
    assert not [v for r, v in enumerate(values, 1) if v in shared(result, f"s0r{r}c1")]


def test_r3_2_the_program_that_wrote_a_workbook_is_no_hidden_content():
    from openpyxl import Workbook

    from documents.xlsx_adapter import XlsxAdapter

    book = Workbook()
    book.active.append(["Patient"])
    book.properties.creator = "Sarah Lee"
    raw, out = io.BytesIO(), io.BytesIO()
    book.save(raw)
    with zipfile.ZipFile(raw) as source, zipfile.ZipFile(out, "w") as target:
        for item in source.infolist():
            data = source.read(item)
            if item.filename == "docProps/app.xml":
                data = data.replace(b"</Properties>", b"<Company>Lakeview Rheumatology</Company><TotalTime>12</TotalTime></Properties>")
            target.writestr(item, data)
    hidden = [u.text for u in XlsxAdapter().read(out.getvalue(), "job-a").units if u.hidden]
    assert "Lakeview Rheumatology" in hidden and "Sarah Lee" in hidden          # a company and a person are
    assert not [t for t in hidden if "openpyxl" in t.lower() or "Excel" in t or t == "12"]


# -- the code of a picture download, read back with a character too many (R5.4, D-32): 5 of 700 small pictures stopped themselves
@pytest.fixture()
def numbered(monkeypatch):
    """Codes that are mostly figures, as every twentieth or so is: those the rules take for a number of the patient's."""
    codes = iter("75HX61 592C21 6354W5".split())
    monkeypatch.setattr("deid.vault.memory.new_token", lambda category: f"[{category}-{next(codes)}]")


def _reviewed(engine):
    result = engine.process_document(doc_of(sheet([["Patient", "MRN"], ["Maria Gonzalez", "4482913"]]), source="xlsx"))
    return result, shared(result, "s0r1c0"), shared(result, "s0r1c1")


@pytest.mark.parametrize("read", [lambda code: code[:-1] + code[-2] + "]", lambda code: code[:-1] + "1", lambda code: code.replace("]", ""),
                                  lambda code: code[:-3] + "7" + code[-3:], lambda code: code[:-2] + "]"],
                         ids=["the last letter twice", "the bracket as a 1", "no bracket", "one letter more inside", "one letter less"])
def test_r5_4_a_code_read_a_letter_off_does_not_stop_the_download(engine, numbered, read):
    result, patient, mrn = _reviewed(engine)
    for code in (patient, mrn):
        assert engine.rescan_export(f"Seen: {read(code)} today, stable.".encode(), result) == []


@pytest.mark.parametrize("read", ["MRN-6O54255", "MRN-605A25", "PATIENT-75O1B11"])
def test_r5_4_a_look_alike_is_no_second_mistake_in_a_code(engine, monkeypatch, read):
    """An O for a 0 beside a letter read twice: one of a few thousand small pictures stopped itself for it."""
    codes = iter("750181 605425".split())
    monkeypatch.setattr("deid.vault.memory.new_token", lambda category: f"[{category}-{next(codes)}]")
    result, _, _ = _reviewed(engine)
    assert engine.rescan_export(f"Seen: [{read}] today, stable.".encode(), result) == []


@pytest.mark.parametrize("wrong", [("PATIENT", "PATIENI"), ("MRN", "MRI")])
def test_r5_4_a_code_is_known_with_a_wrong_letter_in_its_type(engine, monkeypatch, wrong):
    codes = iter("39Y8QY 623YR0".split())
    monkeypatch.setattr("deid.vault.memory.new_token", lambda category: f"[{category}-{next(codes)}]")
    result, patient, mrn = _reviewed(engine)
    read = next(code for code in (patient, mrn) if wrong[0] in code).replace(*wrong)
    assert engine.rescan_export(f"Patient: {read[1:]}".encode(), result) == []                          # its first bracket lost too
    assert engine.rescan_export(f"Patient: {read[1:]} Dr. Maria Gonzalez, MRN 4482913.".encode(), result)      # what stands beside it is checked


def test_r5_4_only_a_code_of_this_file_may_be_read_a_letter_off(engine, numbered):
    result, patient, mrn = _reviewed(engine)
    kind, code = mrn[1:-1].split("-")
    other = "".join("2" if ch != "2" else "3" for ch in code[:3]) + code[3:]
    for text in ("MRN-4482913", "MRN: 4482913", f"MRN-{other}7", f"{patient} Dr. Maria Gonzalez"):
        assert engine.rescan_export(f"Seen: {text} today.".encode(), result), text
    assert engine.rescan_export(f"Seen: {mrn[1:-1]}7 today.".encode())          # without the file's own decisions nothing is known
