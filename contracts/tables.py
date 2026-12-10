"""What the headers of a table say about its columns (contract 0.7.0, D-45).

Shared by the adapters (documents/), which set `ContentUnit.column_category` for known identifier
columns, and by the privacy engine (deid/), which plans every column of a table from its header:
a CSV file, a sheet of a workbook, a table in a Word file and a table found on a PDF page.

- `header_category(text)`: the identifier category a column header names ("Patient name" ->
  PATIENT, "MRN" -> MRN, "Date of birth" -> DATE), or None.
- `clinical_header(text)`: the header names clinical values (vital signs, lab results, doses):
  a value of such a column that has the shape of a measurement (`MEASURE`) is not an identifier.
- `find_header_row(rows)`: which of the first rows of a table is its header. A sheet often starts
  with a title row ("Lab results - November") above the header.

No document text is kept here; these are fixed word lists.
"""

from __future__ import annotations

import re

HEADER_CATEGORIES: dict[str, tuple[str, ...]] = {
    "PATIENT": ("name", "patientname", "patient", "fullname", "firstname", "lastname", "surname", "givenname",
                "middlename", "maidenname", "patientfirstname", "patientlastname", "patientfullname", "ptname",
                "membername", "clientname", "residentname"),
    "DOCTOR": ("doctor", "physician", "provider", "providername", "attending", "referringphysician",
               "referringprovider", "pcp", "orderingphysician", "orderingprovider", "orderedby", "clinician",
               "signedby", "attendingphysician", "renderingprovider", "prescriber"),
    "PERSON": ("contact", "contactname", "emergencycontact", "guarantor", "nextofkin", "spouse", "parentname",
               "guardian", "caregiver"),
    "MRN": ("mrn", "medicalrecordnumber", "medicalrecordno", "chartnumber", "chartid", "patientid", "patientref",
            "patientreference", "patientnumber", "patientno", "patientnum", "ptid", "ptref", "personid", "chartno",
            "recordnumber"),
    "DATE": ("dob", "dateofbirth", "birthdate", "birthday", "date", "visitdate", "admitdate", "admissiondate",
             "dischargedate", "servicedate", "dateofservice", "dos", "appointmentdate", "encounterdate",
             "dateofdeath", "dod", "collectiondate", "proceduredate", "collected", "collectedon", "resultdate",
             "orderdate", "reportdate", "surgerydate", "deathdate"),
    "PHONE": ("phone", "phonenumber", "telephone", "tel", "mobile", "mobilephone", "cell", "cellphone",
              "homephone", "workphone", "contactnumber"),
    "FAX": ("fax", "faxnumber"),
    "EMAIL": ("email", "emailaddress", "mail"),
    "STREET": ("address", "streetaddress", "street", "address1", "address2", "addressline1", "addressline2",
               "homeaddress", "mailingaddress"),
    "CITY": ("city", "town"),
    "ZIP": ("zip", "zipcode", "postalcode", "postcode"),
    # Ages: the AGE rule keeps 89 and under and writes "90+" above. "aging_bucket" is not an age.
    "AGE": ("age", "patientage", "ptage", "memberage", "ageyears", "ageinyears", "ageyrs", "currentage",
            "ageatvisit", "ageatservice", "ageatadmission", "ageatencounter", "ageatdeath"),
    "HEALTH_PLAN": ("memberid", "membernumber", "subscriberid", "policynumber", "insuranceid", "healthplanid",
                    "beneficiaryid", "groupnumber", "insurancenumber", "medicaidid", "medicareid"),
    "SSN": ("ssn", "socialsecuritynumber", "socialsecurity", "sin"),
    "ACCOUNT": ("account", "accountnumber", "acct", "accountno", "billingaccount"),
    "LICENSE": ("license", "licensenumber", "driverslicense", "npi", "dea"),
    "ID": ("encounterid", "visitid", "claimid", "claimnumber", "accessionnumber", "specimenid", "orderid",
           "accession", "requisition", "requisitionnumber"),
    "USERNAME": ("username", "userid", "login"),
    "URL": ("url", "website"),
    "IP": ("ip", "ipaddress"),
    "DEVICE": ("deviceid", "serialnumber", "deviceserial"),
    "VEHICLE": ("vin", "licenseplate", "plate"),
}
BY_HEADER = {header: category for category, headers in HEADER_CATEGORIES.items() for header in headers}
# Headers that name a person only when the values look like people's names: in a medication or
# test table "Name" is the drug or the test.
AMBIGUOUS_NAME_HEADERS = frozenset({"name", "fullname", "contact"})

# Normalized headers of clinical values. A value of such a column that has the shape of a
# measurement is left as written; any other value is checked like free text.
CLINICAL_HEADERS = frozenset({
    "bp", "bloodpressure", "sbp", "dbp", "systolic", "diastolic", "pulse", "hr", "heartrate", "temp", "temperature",
    "tempc", "tempf", "rr", "resprate", "respiratoryrate", "resp", "spo2", "o2sat", "o2sats", "sao2", "sat", "sats",
    "weight", "wt", "weightkg", "weightlb", "weightlbs", "height", "ht", "heightcm", "bmi", "pain", "painscore",
    "result", "results", "value", "values", "resultvalue", "test", "testname", "lab", "labs", "labtest", "analyte",
    "component", "unit", "units", "refrange", "referencerange", "range", "normalrange", "reference", "flag",
    "abnormal", "interpretation", "medication", "medications", "med", "meds", "drug", "drugs", "dose", "dosage",
    "strength", "frequency", "freq", "route", "sig", "quantity", "qty", "refills", "started", "start", "stopped",
    "duration", "diagnosis", "diagnoses", "dx", "icd", "icd10", "icd10code", "cpt", "code", "procedure",
    "problem", "problems", "allergy", "allergies", "reaction", "severity", "vital", "vitals", "vitalsign",
    "finding", "findings", "specimen", "method", "scale", "side", "laterality", "notes", "comment", "comments",
})
# Of those, the headers whose values are free text: checked as text, never skipped.
FREE_TEXT_HEADERS = frozenset({"notes", "comment", "comments", "finding", "findings", "diagnosis", "diagnoses",
                               "problem", "problems"})

# A measurement, a lab value or a short clinical code as written in a table cell: "128/82", "76",
# "36.8 C", "71 kg", "<0.5", "7.4 %", "15 mg weekly", "1 mg daily", "2+", "positive", "H", "N/A".
_UNIT = (r"(?:mg|mcg|ug|µg|g|kg|lb|lbs|oz|ml|mL|l|L|dl|dL|mmol|umol|µmol|nmol|pmol|meq|mEq|iu|IU|u|U|units?|"
         r"cm|mm|m|in|ft|bpm|/min|mmhg|mmHg|kpa|kPa|°c|°f|°C|°F|c|C|f|F|%|cells|x10\^?\d+|10\^?\d+|h|hr|hrs|"
         r"min|mins|s|sec|days?|weeks?|wks?|months?|mos?|years?|yrs?|y|ng|pg|fl|fL|ratio|score|points?)")
_PER = rf"(?:\s*/\s*{_UNIT})?"
_FREQUENCY = (r"(?:daily|weekly|monthly|nightly|twice daily|once daily|bid|tid|qid|qd|qhs|qam|qpm|prn|"
              r"q\d+h|every \d+ (?:hours|days|weeks)|at bedtime|as needed)")
_NUMBER = r"[<>≤≥~]?\s*[-+]?\d+(?:[.,]\d+)?"
MEASURE = re.compile(
    rf"(?i)^\s*(?:"
    rf"{_NUMBER}(?:\s*(?:-|–|to)\s*{_NUMBER})?(?:\s*/\s*{_NUMBER})?(?:\s*{_UNIT}{_PER})?(?:\s+{_FREQUENCY})?\+?"
    rf"|(?:positive|negative|pos|neg|normal|abnormal|high|low|h|l|n|nil|none|trace|detected|not detected|"
    rf"reactive|non-reactive|nonreactive|n/a|na|-|—|\+{{1,4}}|yes|no)"
    rf")\s*$")


def normalize_header(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").casefold())


def header_category(text: str) -> str | None:
    """The identifier category a column header names, or None."""
    return BY_HEADER.get(normalize_header(text))


def clinical_header(text: str) -> bool:
    """The header names clinical values whose measurements are not identifiers."""
    key = normalize_header(text)
    return key in CLINICAL_HEADERS and key not in FREE_TEXT_HEADERS


def measure_like(text: str) -> bool:
    """A measurement or lab value. Five or more digits in a row are never one here: they can be a
    record number, a phone number or a ZIP code, so such a cell is checked like any other."""
    return bool(MEASURE.match(text or "")) and not re.search(r"\d{5,}", text)


_LABEL = re.compile(r"^[^\W\d_][\w '’/&().#%+-]*$")


def label_like(text: str) -> bool:
    """A header cell: a short label, not a value. Words, at most six of them and 40 characters,
    starting with a letter; a number is allowed only after a word ("Address 2", "Test 1")."""
    text = (text or "").strip().rstrip(":")
    if not text or len(text) > 40 or len(text.split()) > 6:
        return False
    return bool(_LABEL.match(text))


def known_header(text: str) -> bool:
    return header_category(text) is not None or normalize_header(text) in CLINICAL_HEADERS


MAX_TITLE_ROWS = 10


def key_value_table(rows: dict[int, dict[int, str]]) -> bool:
    """A table of labels and values side by side ("MRN | 4482913", "Weight | 71 kg"): at most three
    columns, and two or more rows whose first cell is a header this module knows."""
    width = {c for row in rows.values() for c in row}
    if not width or len(width) > 3:
        return False
    firsts = [row[min(row)] for row in rows.values() if len(row) >= 2]
    return sum(known_header(t) for t in firsts) >= 2


def find_header_row(rows: dict[int, dict[int, str]]) -> int | None:
    """The row (key of `rows`) that is the table's header, or None when it has none.

    `rows` maps row number to {column: text} for the filled cells. The header is the first of the
    first `MAX_TITLE_ROWS` rows that has two or more filled cells, all of them labels, with a row
    below it, and that either names a column this module knows or is followed by a row that is not
    all labels. Rows above it are titles or notes and are read as free text."""
    if key_value_table(rows):
        return None
    order = sorted(rows)
    for i, number in enumerate(order[:MAX_TITLE_ROWS]):
        cells = [t for t in rows[number].values() if t and t.strip()]
        if len(cells) < 2 or not all(label_like(t) for t in cells) or i + 1 >= len(order):
            continue
        below = [t for t in rows[order[i + 1]].values() if t and t.strip()]
        if any(known_header(t) for t in cells) or not all(label_like(t) for t in below):
            return number
    return None


def looks_like_names(values: list[str]) -> bool:
    """Most values of a column look like people's names: two to four capitalized words of letters."""
    filled = [v.strip() for v in values if v and v.strip()]
    if not filled:
        return False
    named = sum(bool(re.fullmatch(r"(?:[A-ZÀ-Þ][\w'’.-]*,?\s+){1,3}[A-ZÀ-Þ][\w'’.-]*", v)) for v in filled)
    return named * 2 >= len(filled)
