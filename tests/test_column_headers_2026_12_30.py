"""A column is left unread only when its header is an amount or a label as a word, never as letters inside another word
(R3.3, D-27, D-71). An outside review of 1.6.1 found "Hospital Account" (ac-count), "Discharge" (dis-charge), "County"
(count-y) and "Number" taken for amounts: record numbers, dates and phone numbers under them were neither replaced nor
asked about, and the file was "ready". Synthetic values only."""

import pytest

from deid.columns import SKIP, header_words, plan_column
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from documents.csv_adapter import CsvAdapter

RECORDS, PHONES = ["4482913", "5512345", "6603318"], ["4195550142", "4195550188", "4195550199"]
DATES, EXPORTED = ["03141961", "11182026", "07041988"], ["4482913.0", "5512345.0", "6603318.0"]
NOT_AMOUNTS = [
    "Hospital Account", "Patient Account", "Guarantor Account", "HospitalAccount", "HOSPITAL ACCOUNT", "patient_account", "Accounts",
    "Number", "Numbers", "Num", "County", "Country", "Discharge", "Date of discharge", "Birthdays", "Holidays", "Receipt", "Guidelines",
    "Corporate", "Summary", "Minor", "Verbal", "Counselor", "Lineage", "Maxim", "Coffee", "Underscore", "Hosp Acct", "HAR", "Beeper"]


def checked(header, values):
    doc = CsvAdapter().read((f"{header},note\n" + "".join(f"{v},ok\n" for v in values)).encode(), "job-1")
    result = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=()).process_document(doc)
    text = "\n".join(result.redacted_units.values())
    return result, [v for v in values if v in text]


@pytest.mark.parametrize("header", NOT_AMOUNTS)
@pytest.mark.parametrize("values", [RECORDS, PHONES, DATES, EXPORTED], ids=["records", "phones", "dates", "exported"])
def test_d71_numbers_that_can_be_a_person_s_are_never_passed_by(header, values):
    result, left = checked(header, values)
    assert not left or result.gate != "PASS", (header, left)


@pytest.mark.parametrize("header", ["Hospital Account", "Patient Account", "Hosp Acct", "HAR", "CSN", "FIN", "Chart", "Chart #", "Encounter", "Claim",
                                    "Policy", "Number", "Discharge", "Case Number", "EMPI", "Order", "Beeper", "Contact"])
@pytest.mark.parametrize("values", [["48291", "551234", "7712"], ["48291", "551234"] * 6, ["A48291", "A55123", "B7712"], RECORDS * 5],
                         ids=["widths", "visits", "letters", "repeated"])
def test_d71_record_numbers_of_any_length_and_on_many_rows_are_replaced(header, values):
    assert checked(header, values)[1] == []


@pytest.mark.parametrize("header,values", [("NDC", ["00093721410", "00093721510"]), ("CPT", ["99213", "99214", "99213"]), ("Visit", ["2025", "2026"]),
                                           ("Chart", ["reviewed", "pending"])])
def test_d71_a_public_code_a_year_and_a_word_are_no_record_numbers(header, values):
    assert plan_column(header, values).reason != "record_numbers" and plan_column(header, values).action != "whole"


@pytest.mark.parametrize("header", ["Total", "Amount", "Balance", "Count", "Units", "Charges", "Total paid", "line_total"])
@pytest.mark.parametrize("values", [RECORDS, PHONES, DATES], ids=["records", "phones", "dates"])
def test_d71_even_under_an_amount_a_list_of_equally_long_numbers_is_not_passed_by(header, values):
    result, left = checked(header, values)
    assert not left or result.gate != "PASS", (header, left)


@pytest.mark.parametrize("header,values", [
    ("Total", ["125.50", "80.00", "12000.25"]), ("total_cents", ["12550", "80000", "12025"]), ("TotalCharges", ["250", "1200", "75"]),
    ("Number of visits", ["3", "12", "4"]), ("num_lines", ["1", "2", "3"]), ("Units", ["1", "2", "30"]), ("billedamt", ["150", "95", "2000"]),
    ("Amount paid", ["0", "150", "1200000"]), ("Unpaid balance", ["10", "0", "7"]), ("days", ["1", "30", "92"])])
def test_d27_amounts_and_counts_are_still_left_as_written(header, values):
    assert plan_column(header, values).action == SKIP


@pytest.mark.parametrize("header", ["Payer contact", "Carrier phone", "Workflow owner", "Insurer rep", "Payer member", "Payer group"])
def test_d71_a_person_or_number_at_the_payer_is_not_the_payer(header):
    assert plan_column(header, ["Maria Gonzalez", "Omar Haddad", "Maria Gonzalez"]).action != SKIP


@pytest.mark.parametrize("header", ["payer", "Payer name", "payer_canonical", "PayerCanonical", "payercanonical", "claim status", "statusmixed",
                                    "Financial class", "financialclass", "aging_bucket", "Escalation level", "Line of business", "LOB"])
def test_d27_the_payer_and_the_status_are_still_labels(header):
    assert plan_column(header, ["Aetna", "Cigna", "Aetna"]).action == SKIP


def test_d71_a_header_is_read_in_words():
    assert header_words("HospitalAccount") == ["hospital", "account"] and header_words("PATIENT_ACCOUNT no.") == ["patient", "account", "no"]
    assert header_words("totalcents") == ["total", "cents"] and header_words("County") == ["county"] and header_words("Discharge") == ["discharge"]


@pytest.mark.parametrize("header", ["Hospital Account", "Hospital Name", "Hospital Charges", "Hospital Visits", "Clinic Acct"])
def test_d18_a_column_name_with_the_word_hospital_is_no_hospital(header):
    result, _ = checked(header, RECORDS)
    assert header in result.redacted_units.values()


def test_d18_the_name_of_a_hospital_in_the_first_row_is_still_replaced():
    result, _ = checked("Hospital Saint Agnes", RECORDS)
    assert not any("Agnes" in text for text in result.redacted_units.values())
