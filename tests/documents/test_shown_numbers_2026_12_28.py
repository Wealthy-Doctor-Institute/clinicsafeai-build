"""Numbers of a workbook as the sheet shows them (R3.3, D-45): a time a program saved a hair under the minute, seconds,
a length of time over a day, and record numbers, ZIP codes and phone numbers whose format fills the zeros and dashes
in. Synthetic data only."""
import datetime as dt
import io

import openpyxl
import pytest

from contracts import DocumentResult
from documents import XlsxAdapter
from documents.export import DocumentWriter


def workbook(value, code) -> bytes:
    book = openpyxl.Workbook()
    book.active["A1"] = "Seen"
    book.active["A2"] = value
    book.active["A2"].number_format = code
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def shown(value, code) -> str:
    return next(u.text for u in XlsxAdapter().read(workbook(value, code), "j").units
                if u.locator.kind == "xlsx_cell" and u.locator.row == 1)


@pytest.mark.parametrize("value, code, text", [
    (44197.3333333333, "yyyy-mm-dd hh:mm", "2021-01-01 08:00"),      # as LibreOffice saves 8 o'clock
    (0.33333333333, "h:mm", "08:00"), (44197.9999999999, "yyyy-mm-dd hh:mm", "2021-01-02"),
    (dt.time(23, 59, 59), "hh:mm:ss", "23:59:59"), (0.00659722222222222, "mm:ss", "00:09:30"),
    (dt.timedelta(hours=26, minutes=30), "[h]:mm", "26:30"), (dt.timedelta(minutes=95), "[mm]:ss", "95:00"),
    (dt.timedelta(seconds=12.4), "mm:ss.0", "00:00:12.4"),
    (dt.datetime(2024, 3, 14, 8, 0), "m/d/yy h:mm", "2024-03-14 08:00"),
])
def test_r3_3_times_are_read_as_the_sheet_shows_them(value, code, text):
    assert shown(value, code) == text


@pytest.mark.parametrize("value, code, text", [
    (482913, "00000000", "00482913"), (2139, "00000", "02139"), (123456789, r"000\-00\-0000", "123-45-6789"),
    (4195550182, r"[<=9999999]###\-####;\(###\)\ ###\-####", "(419) 555-0182"),
    (5550182, r"[<=9999999]###\-####;\(###\)\ ###\-####", "555-0182"), (436041234, r"00000\-0000", "43604-1234"),
    (12.5, "00000", "12.5"), (-5, "000", "-5"), (71, "0", "71"), (71, "0.0", "71"), (1200, "#,##0", "1200"), (7, "00", "07"),
])
def test_r3_3_a_number_with_a_filled_in_format_is_read_as_the_sheet_shows_it(value, code, text):
    assert shown(value, code) == text


@pytest.mark.parametrize("value, code", [(0.3333333333333333, "h:mm"), (dt.timedelta(hours=26, minutes=30), "[h]:mm"),
                                         (7, "00"), (482913, "00000000")])
def test_d45_a_value_left_as_written_stays_the_number_it_was(value, code):
    data = workbook(value, code)
    doc = XlsxAdapter().read(data, "j")
    result = DocumentResult(doc.job_id, [], {u.unit_id: u.text for u in doc.units}, "PASS")
    out = DocumentWriter().write(doc, result, "xlsx", source=data)
    before, after = (openpyxl.load_workbook(io.BytesIO(d)).active["A2"] for d in (data, out))
    assert after.value == before.value and after.number_format == before.number_format


def test_d45_a_time_whose_format_is_not_kept_is_written_as_the_text_it_showed():
    data = workbook(0.3333333333333333, '"Seen at "h:mm')
    doc = XlsxAdapter().read(data, "j")
    out = DocumentWriter().write(doc, DocumentResult(doc.job_id, [], {u.unit_id: u.text for u in doc.units}, "PASS"), "xlsx", source=data)
    assert openpyxl.load_workbook(io.BytesIO(out)).active["A2"].value == "08:00"
