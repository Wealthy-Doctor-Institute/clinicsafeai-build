"""What a physician gets back is the file that went in: the same table, each name once and in its place (bug hunt of
2027-01-01). Through the service with the real readers and writers. Invented people only."""

import csv
import io
import zipfile

import pytest

from app.engine.main import default_registry
from documents.xlsx_adapter import _fifteen_digits
from tests.fixtures.synthetic.generate import build_xlsx

from .conftest import PIN

PEOPLE = [["Kwame Al-Sayed", "4122746", "0095"], ["Olivia Haddad", "3090278", "0031"], ["Priya Whitcombe", "7194329", "0068"]]


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


def opened(client, name, data):
    job = client.post("/v1/jobs", files={"file": (name, data, "application/octet-stream")}).json()
    return f"/v1/jobs/{job['job_id']}"


def units(client, url):
    return client.get(url + "/view").json()["units"]


def downloaded(client, url, fmt):
    for unit in units(client, url):
        for h in unit["highlights_original"]:
            if h["status"] == "review":
                client.post(f"{url}/findings/{h['finding_id']}", json={"action": "remove"})
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    answer = client.post(url + "/export", json={"format": fmt})
    assert answer.status_code == 200, answer.text
    return answer.content


def restored(client, name, data):
    answer = client.post("/v1/restore/file", files={"file": (name, data, "application/octet-stream")}, data={"pin": PIN})
    assert answer.status_code == 200 and answer.headers["x-unknown-count"] == "0"
    return answer.content


def table(rows, delimiter, quoting=csv.QUOTE_ALL):
    out = io.StringIO(newline="")
    csv.writer(out, delimiter=delimiter, quoting=quoting, lineterminator="\r\n").writerows(rows)
    return out.getvalue().encode()


@pytest.mark.parametrize("delimiter", [",", ";", "\t", "|"])
@pytest.mark.parametrize("quoting", [csv.QUOTE_ALL, csv.QUOTE_MINIMAL])
def test_r3_3_a_table_with_every_field_in_quotes_is_read_in_its_columns(client, delimiter, quoting):
    """With tabs between quoted fields, nothing but tabs was left of each line once the quotes were taken out. Those lines
    counted as empty, so the file was read with commas: one column, no header, and a download of one column."""
    rows = [["Name", "MRN", "Code"], *PEOPLE]
    url = opened(client, "list.csv", table(rows, delimiter, quoting))
    found = units(client, url)
    assert [u["original"] for u in found] == [cell for row in rows for cell in row]
    assert all(u["highlights_original"] for u in found[3:] if u["locator"]["col"] < 2)
    shared = downloaded(client, url, "csv")
    assert [len(row) for row in csv.reader(io.StringIO(shared.decode(), newline=""), delimiter=delimiter)] == [3] * 4
    assert restored(client, "list.csv", shared) == table(rows, delimiter, quoting=csv.QUOTE_MINIMAL)


def sheet(rows):
    cells = [[f'<c r="{"ABCDE"[c]}{r}"><v>{value}</v></c>' if isinstance(value, float) or value[:1].isdigit() else
              f'<c r="{"ABCDE"[c]}{r}" t="inlineStr"><is><t>{value}</t></is></c>' for c, value in enumerate(row)]
             for r, row in enumerate(rows, start=1)]
    return ('<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            + "".join(f'<row r="{r}">{"".join(row)}</row>' for r, row in enumerate(cells, start=1)) + "</sheetData></worksheet>")


@pytest.mark.parametrize("stored, shown", [
    ("82.069999999999993", "82.07"), ("719.67999999999995", "719.68"), ("4.5999999999999996", "4.6"),
    ("0.30000000000000004", "0.3"), ("7.0000000000000007E-2", "0.07"), ("12.300000000000001", "12.3"),
])
def test_r3_5_a_lab_value_is_read_as_the_sheet_shows_it_and_stays_a_number(client, stored, shown):
    """Excel saves most decimals with 17 digits and shows 15. Read as saved, "82.069999999999993" had a telephone number in
    it: the download had "82.[PHONE-18D4JX]" for a CRP of 82.07."""
    rows = [["Patient", "CRP", "Visit", "Comment"], *[[name, stored, "3", "stable"] for name, _, _ in PEOPLE]]
    url = opened(client, "labs.xlsx", build_xlsx([("Labs", sheet(rows), False)]))
    read = [u for u in units(client, url) if u["locator"]["kind"] == "xlsx_cell" and u["locator"]["col"] == 1][1:]
    assert [(u["original"], u["redacted"], u["highlights_original"]) for u in read] == [(shown, shown, [])] * 3
    written = zipfile.ZipFile(io.BytesIO(downloaded(client, url, "xlsx"))).read("xl/worksheets/sheet1.xml").decode()
    assert written.count(f"<v>{stored}</v>") == 3                  # exactly as it was, for what is calculated with it


@pytest.mark.parametrize("stored, shown", [
    ("82.069999999999993", "82.07"), ("7.1999999999999993", "7.2"), ("-0.10000000000000001", "-0.1"), ("36.6", "36.6"), ("5", "5"),
    ("1234567890123450", "1234567890123450"), ("99887766554433221100", "99887766554433221100"),      # a record number stays one, digit for digit
    ("1.2345678901234567E-5", "1.2345678901234567E-5"), ("text", "text"), ("", ""),
])
def test_r35_only_a_decimal_is_shortened(stored, shown):
    assert _fifteen_digits(stored) == shown
