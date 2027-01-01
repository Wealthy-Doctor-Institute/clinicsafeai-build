"""F-15: two numbers in a table cell ("3/14", "11-02", "2024-03") are a date unless the header names a measurement written
like that or the whole column shows that it holds none, and a number under "Specimen" is a record number. Every case goes
from the file to the download and its re-scan. Invented data only."""
import csv
import io
import random
import re
import time
import zipfile

import pytest

from contracts.tables import names_month, number_pairs
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents import XlsxAdapter
from documents.export import DocumentWriter
from tests.support.engine_run import _checked, run_table
from tests.test_tables_2026_12_09 import doc_of, docx_table

MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
EVENTS = ["Started", "Stopped", "Last dose", "Onset", "Collected", "Resulted", "Drawn", "Given", "Next due", "Refill", "Visit",
          "Start", "End", "Administered", "Collected on", "Dose given", "Dose 1", "Onset of pain", "BP taken", "Last colonoscopy"]
MONTHLESS = re.compile(r"(?:\[[A-Z_]+(?:-[0-9A-Z]{6})?\]|(?:19|20)\d\d)?")     # nothing, a tag or code, or a year


def workbook(rows):
    """The bytes of a workbook with one sheet, every cell typed as text."""
    lines = "".join(f'<row r="{r}">' + "".join(
        f'<c r="{chr(65 + c // 26 - 1) if c > 25 else ""}{chr(65 + c % 26)}{r}" t="inlineStr"><is><t>{text.replace("<", "&lt;")}</t></is></c>'
        for c, text in enumerate(row) if text) + "</row>" for r, row in enumerate(rows, 1))
    parts = {
        "[Content_Types].xml": f'<Types xmlns="{PACKAGE}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-'
            'package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-'
            'officedocument.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="r1" Type="{OFFICE}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}"><sheets><sheet name="Sheet1" sheetId="1" r:id="r1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{PACKAGE}/relationships"><Relationship Id="r1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{MAIN}"><sheetData>{lines}</sheetData></worksheet>'}
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as package:
        for name, text in parts.items():
            package.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + text)
    return out.getvalue()


def engine_for():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def download(rows, kind):
    """(the checked file, the rows of its download, what the re-scan of the download reports)."""
    engine = engine_for()
    if kind == "csv":
        source = io.StringIO()
        csv.writer(source).writerows(rows)
        done, source = run_table(rows, engine=engine), source.getvalue().encode()
    else:
        source = workbook(rows)
        done = _checked(XlsxAdapter().read(source, "a"), None, engine)
    out = DocumentWriter().write(done.doc, done.result, kind, source=source)
    (table, text), = DocumentWriter().read_back(out, kind)
    return done, list(csv.reader(io.StringIO(text.decode("utf-8-sig")))), engine.rescan_export(text, done.result, table=table)


def invented_dates(seed, count=8):
    """Dates with a month in each way a cell writes them, each list in one way."""
    draw = random.Random(seed)
    days = [(draw.randint(1, 12), draw.randint(1, 28), draw.randint(2015, 2026)) for _ in range(count)]
    return {"m/d": [f"{m}/{d}" for m, d, _ in days], "mm/dd": [f"{m:02}/{d:02}" for m, d, _ in days],
            "d/m": [f"{d}/{m}" for m, d, _ in days], "mm-dd": [f"{m:02}-{d:02}" for m, d, _ in days],
            "m-d": [f"{m}-{d}" for m, d, _ in days], "yyyy-mm": [f"{y}-{m:02}" for m, _, y in days],
            "m/yyyy": [f"{m}/{y}" for m, _, y in days], "yyyy/m": [f"{y}/{m}" for m, _, y in days],
            "about": [f"~{m}/{d}" for m, d, _ in days], "two": [f"{m:02}-{d:02} to {m:02}-28" for m, d, _ in days],
            "listed": [f"{m}-{d}, {m}-{d + 1}" for m, d, _ in days], "mm/yy": [f"{m:02}/{y % 100}" for m, _, y in days]}


WRITTEN = list(invented_dates(0))


# -- every column holds an identifier or a date; none is shared --------------------------------------------------
@pytest.mark.parametrize("kind", ["csv", "xlsx"])
@pytest.mark.parametrize("written", WRITTEN)
def test_f15_no_date_under_an_event_is_shared(kind, written):
    columns = [invented_dates(seed)[written] for seed in range(len(EVENTS))]
    rows = [["MRN", *EVENTS]] + [[str(44829131 + 7 * i), *(column[i] for column in columns)] for i in range(len(columns[0]))]
    done, shared, found = download(rows, kind)
    assert shared[0] == rows[0] and done.asked == () and found == []
    for row in shared[1:]:
        for header, cell in zip(rows[0], row, strict=True):
            assert all(MONTHLESS.fullmatch(part) for part in re.split(r" to |, ", cell)), (header, written)
    if "yyyy" in written:                                       # the year stays, as everywhere
        assert [row[1] for row in shared[1:]] == [re.search(r"\d{4}", value)[0] for value in columns[0]]


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_f15_one_table_with_an_identifier_in_every_column(kind):
    columns = {"Patient name": "Maria Gonzalez", "MRN": "4482913", "Started": "3/14", "Stopped": "11-02", "Specimen": "4821",
               "Sample": "731", "Order": "60214", "Accession": "S24-1182", "Onset": "2024-03", "Visit": "4/9", "Drawn": "14/3",
               "Given": "3/2023", "Phone": "(419) 555-0182", "Status": "10-07", "Result": "9/28", "Dose": "08/21"}
    _, shared, found = download([list(columns), list(columns.values())], kind)
    assert found == [] and all(MONTHLESS.fullmatch(cell) for cell in shared[1]), shared[1]


@pytest.mark.parametrize("header", ["Specimen", "Specimen #", "Specimen no.", "Sample", "Accession no", "Order", "Lab order"])
def test_f15_a_number_that_names_a_specimen_or_an_order_is_replaced_beside_words(header):
    rows = [["Test", header, "Result"], ["Glucose", "Serum", "98"], ["Sodium", "4821", "141"], ["Potassium", "731", "4.1"], ["Urea", "AB-20417", "12"]]
    done, shared, found = download(rows, "csv")
    assert shared[1][1] == "Serum" and all(row[1].startswith("[ID-") for row in shared[2:]) and found == [] and done.asked == ()
    assert [row[2] for row in shared] == [row[2] for row in rows]


@pytest.mark.parametrize("header", ["Started", "Stopped", "Onset", "Resulted", "Given", "Next due", "End"])
def test_f15_a_number_that_is_no_time_and_no_amount_under_an_event_is_replaced(header):
    rows = [["Drug", header], ["Lisinopril", "4821"], ["Metformin", "7733"], ["Warfarin", "1430"], ["Atenolol", "2500"], ["Aspirin", "2024"], ["Iron", "12"]]
    done, shared, found = download(rows, "csv")
    assert [row[1].startswith("[ID-") for row in shared[1:]] == [True, True, False, False, False, False] and found == [] and done.asked == ()
    assert [row[1] for row in shared[3:]] == ["1430", "2500", "2024", "12"]


@pytest.mark.parametrize("header", ["Result", "Value", "Procedure", "Flu shot", "Status", "", "Comment"])
def test_f15_a_column_of_nothing_but_dates_is_dates_whatever_its_header(header):
    for written in ("m/d", "mm-dd", "yyyy-mm", "d/m"):
        rows = [["MRN", header]] + [[str(44829131 + i), value] for i, value in enumerate(invented_dates(5)[written])]
        done, shared, found = download(rows, "csv")
        assert all(MONTHLESS.fullmatch(row[1]) for row in shared[1:]) and not done.asked and not found, written


def test_f15_dates_in_the_header_row_of_a_flowsheet_and_above_it():
    _, shared, found = download([["11-02", "", ""], ["Test", "11-09", "11-16"], ["Glucose", "98", "101"], ["Sodium", "141", "139"]], "csv")
    assert not re.search(r"11-\d\d", str(shared)) and found == [] and shared[2] == ["Glucose", "98", "101"]


# -- Word and PDF tables, and tables with their names down the side ---------------------------------------------
@pytest.mark.parametrize("place", ["docx_part", "page_block"])
def test_f15_word_and_pdf_tables_go_the_same_way(place):
    rows = [["Drug", "Dose", "Started", "Last dose", "Pain"], ["Metformin", "1/2", "11-02", "3/14", "6/10"], ["Lisinopril", "1-2", "2024-03", "4-7", "3/10"]]
    units = docx_table(rows)
    if place == "page_block":
        from contracts import ContentUnit, Locator
        units = [ContentUnit(u.unit_id, u.text, Locator("page_block", page=1, table=0, row=u.locator.row, col=u.locator.col)) for u in units]
    done = _checked(doc_of(units), None, engine_for())
    shared = done.shared.split("\n")
    assert shared[5:10] == ["Metformin", "1/2", "[DATE]", "[DATE]", "6/10"] and shared[10:] == ["Lisinopril", "1-2", "2024", "[DATE]", "3/10"]


@pytest.mark.parametrize("make", [lambda rows: run_table(rows), lambda rows: _checked(doc_of(docx_table(rows)), None, engine_for())])
def test_f15_names_down_the_side_say_what_stands_beside_them(make):
    rows = [["MRN", "4482913"], ["BP", "12/8"], ["Pain", "6/10"], ["Started", "11-02"], ["Onset", "3-9"], ["Specimen", "4821"], ["Weight", "71 kg"]]
    cells = make(rows).shared.split("\n")
    assert cells[3] == "12/8" and cells[5] == "6/10" and cells[7] == cells[9] == "[DATE]" and cells[11].startswith("[ID-") and cells[13] == "71 kg"


def test_f15_in_a_table_of_results_the_row_names_the_test():
    rows = [["Test", "Result"], ["Pain", "6/10"], ["Last colonoscopy", "3/14"], ["MMSE", "28/30"], ["Strength", "4/5"], ["Glucose", "98"]]
    done = run_table(rows)
    assert done.shared.split("\n")[3::2] == ["6/10", "[DATE]", "28/30", "4/5", "98"] and done.asked == ()


# -- the reviewer is asked where neither the header nor the column says it ---------------------------------------
@pytest.mark.parametrize(("header", "values", "asked"), [
    ("Result", ["7.4", "6/10", "positive"], ("6/10",)), ("Value", ["98", "3-5"], ("3-5",)),
    ("B12 shot", ["1/15", "2/15", "3/15"], ("1/15", "2/15", "3/15")), ("Pain consult", ["5/10"], ("5/10",)),
    ("Started", ["0314", "0921"], ("0314", "0921"))])
def test_f15_what_can_be_either_is_asked_about(header, values, asked):
    done = run_table([["MRN", header]] + [[str(44829131 + i), value] for i, value in enumerate(values)])
    assert done.gate == "REVIEW" and done.asked == asked and not any(done.silent(value) for value in asked)


# -- measurements stay byte for byte ----------------------------------------------------------------------------
MEASURED = {
    "BP": ["120/80", "12/8", "118/76"], "Visit BP": ["12/7", "128/82", "11/7"], "Pain": ["6/10", "3/10", "10/10"],
    "Pain score (0-10)": ["2/10", "7/10", "4/10"], "Score": ["11/28", "9/28", "28/28"], "PHQ-9": ["11/27", "4/27", "20/27"],
    "GAD-7": ["5/21", "12/21", "9/21"], "Discharge GCS": ["3/15", "12/15", "15/15"], "MoCA": ["12/30", "26/30", "9/30"],
    "Vision": ["20/40", "20/12", "20/20"], "VA OD": ["20/10", "20/30", "20/12"], "Strength": ["5/5", "4/5", "3/5"],
    "Hip flexion strength R": ["5/5", "2/5", "4/5"], "Ratio": ["2/1", "1/2", "3/1"], "Reference range": ["3.5-5.1", "12-16", "4-11"],
    "Normal range": ["0-2", "11-02", "5-10"], "Reference": ["3.5-5.1", "12-16", "135-145"], "Dose": ["1-0-1", "1/2", "5-10 mg"],
    "Quantity": ["30", "1/2", "90"], "Visits": ["3", "1", "12"], "Grade": ["2-3", "3", "1-2"], "Murmur": ["2/6", "3/6", "1/6"],
    "Fraction": ["1/2", "3/4", "5/25"], "Height": ["5-11", "6-2", "5-4"], "Duration": ["7-10", "3 days", "2-4 weeks"],
    "Frequency": ["1-2", "2-3", "daily"], "Result": ["28/30", "9/30", "11/30"], "Values": ["0-2", "3-5", "10-20"],
    "WBC/hpf": ["0-2", "3-5", "5-10"], "Aging bucket": ["0-30", "31-60", "1-30"], "Reps": ["8-12", "6-10", "10-12"],
    "Pain day 2": ["6/10", "4/10", "5/10"], "Vision OS (corrected)": ["20/12", "6/9", "6/12"],
    "Apgar 1 min": ["9/10", "8/10", "7/10"], "Time given": ["0830", "1430", "0921"], "Last INR": ["2.15", "2.40", "3.05"],
    "Started": ["2021", "ongoing", "3 months"], "Sample size": ["120", "482", "300"], "Order status": ["sent", "final", "sent"],
    "Glucose": ["98", "101", "4821"], "Weight": ["71 kg", "3.14", "80"], "Specimen": ["Serum", "Urine", "Blood"]}


@pytest.mark.parametrize("kind", ["csv", "xlsx"])
def test_f15_measurements_stay_as_written(kind):
    rows = [list(MEASURED)] + [[values[i] for values in MEASURED.values()] for i in range(3)]
    done, shared, found = download(rows, kind)
    changed = {header: row[c] for row, source in zip(shared, rows, strict=True) for c, header in enumerate(MEASURED) if row[c] != source[c]}
    assert changed == {} and done.asked == () and found == []


@pytest.mark.parametrize("header", MEASURED)
def test_f15_a_measurement_stays_in_a_table_of_its_own(header):
    rows = [["MRN", header]] + [[str(44829131 + i), value] for i, value in enumerate(MEASURED[header])]
    done = run_table(rows)
    assert done.shared.split("\n")[3::2] == MEASURED[header] and done.asked == ()


# -- the re-scan of the download agrees with the first check -----------------------------------------------------
def test_f15_the_re_scan_finds_what_the_place_makes_an_identifier():
    rows = [["MRN", "Started", "Specimen", "Pain"], ["4482913", "11-02", "4821", "6/10"], ["4482920", "ongoing", "Serum", "3/10"]]
    engine = engine_for()
    done = run_table(rows, engine=engine)
    back = done.shared.split("\n")[4:8]
    put_back = "\r\n".join([",".join(rows[0]), f"{back[0]},11-02,4821,6/10", "[MRN],ongoing,Serum,3/10"]) + "\r\n"
    found = engine.rescan_export(put_back.encode(), done.result)
    assert [(put_back[f.start:f.end], f.category) for f in found] == [("11-02", "DATE"), ("4821", "ID")]


def test_f15_what_the_reviewer_kept_is_no_finding_in_the_download():
    engine = engine_for()
    done = run_table([["MRN", "Result"], ["4482913", "7.4"], ["4482920", "3-5"]], engine=engine)
    question, = [f for f in done.result.findings if f.status == "review"]
    kept = engine.apply_decision(done.result, question.finding_id, "keep")
    assert "3-5" in kept.redacted_units.values()
    assert engine.rescan_export(b"MRN,Result\r\n[MRN],7.4\r\n[MRN],3-5\r\n", kept) == []


@pytest.mark.parametrize("header", ["Pain", "BP", "Vision", "Height", "Strength", "MoCA", "Dose", "Stage", "Mood"])
def test_f15_a_date_in_the_column_of_a_measurement_it_cannot_be(header):
    done = run_table([["MRN", header], ["4482913", "3/14"], ["4482920", "11/02"], ["4482927", "2024-03"]])
    assert done.shared.split("\n")[3::2] == ["[DATE]", "[DATE]", "2024"]


def test_f15_reading_a_cell_takes_no_longer_than_its_length():
    for text in ("3/14" + " " * 200_000 + "x", "3/14, " * 30_000 + "x", " " * 200_000, "1" * 200_000):
        begun = time.perf_counter()
        assert number_pairs(text) == ()
        assert time.perf_counter() - begun < 1


# -- the shapes ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["7.4", "3/14/24", "2024-03-14", "128/82 mmHg", "1-0-1", "abc", "", "4482913", "555-0182-11", "12-16 weeks"])
def test_f15_what_is_no_pair_of_numbers(text):
    assert number_pairs(text) == ()


@pytest.mark.parametrize(("text", "alone", "under_an_event"), [
    ("3/14", True, True), ("14/3", True, True), ("11\u201302", True, True), ("3 / 14", True, True), ("2024-03", True, True), ("13/45", False, False),
    ("120/80", False, False), ("28/30", False, False), ("12/99", False, True), ("14.03", False, True), ("14.03.", False, True), ("0314", False, True),
    ("0/10", False, False), ("2024-13", False, False), ("2023-2024", False, False), ("0900", False, False)])
def test_f15_what_can_be_a_date_with_its_month(text, alone, under_an_event):
    pair, = number_pairs(text)
    assert (names_month(pair), names_month(pair, event=True)) == (alone, under_an_event)
