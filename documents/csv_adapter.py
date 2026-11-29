"""CSV adapter (R3.3). Every cell is a unit with its row and column; row 0 is the header row.
A column whose header names a known identifier is classified as that category for every row
below the header (schema rule); other columns are scanned as free text by the privacy engine."""

from __future__ import annotations

import csv
import io
import re

from contracts import CanonicalDocument, Locator

from ._text import decode
from .inventory import BINARY_CONTENT, UNREADABLE_ENCODING, Inventory

# Normalized header (letters and digits only, lower case) -> category.
_HEADER_CATEGORIES = {
    "PATIENT": ("name", "patientname", "patient", "fullname", "firstname", "lastname", "surname", "givenname",
                "middlename", "maidenname", "patientfirstname", "patientlastname"),
    "DOCTOR": ("doctor", "physician", "provider", "providername", "attending", "referringphysician",
               "referringprovider", "pcp"),
    "PERSON": ("contact", "contactname", "emergencycontact", "guarantor", "nextofkin", "spouse"),
    "MRN": ("mrn", "medicalrecordnumber", "medicalrecordno", "chartnumber", "chartid", "patientid", "patientref",
            "patientreference", "patientnumber", "patientno", "patientnum", "ptid", "ptref", "personid"),
    "DATE": ("dob", "dateofbirth", "birthdate", "birthday", "date", "visitdate", "admitdate", "admissiondate",
             "dischargedate", "servicedate", "dateofservice", "dos", "appointmentdate", "encounterdate",
             "dateofdeath", "dod", "collectiondate", "proceduredate"),
    "PHONE": ("phone", "phonenumber", "telephone", "tel", "mobile", "mobilephone", "cell", "cellphone",
              "homephone", "workphone"),
    "FAX": ("fax", "faxnumber"),
    "EMAIL": ("email", "emailaddress"),
    "STREET": ("address", "streetaddress", "street", "address1", "address2", "addressline1", "addressline2",
               "homeaddress", "mailingaddress"),
    "CITY": ("city", "town"),
    "ZIP": ("zip", "zipcode", "postalcode", "postcode"),
    # Ages: the AGE rule keeps 89 and under and writes "90+" above. "aging_bucket" is not an age.
    "AGE": ("age", "patientage", "ptage", "memberage", "ageyears", "ageinyears", "ageyrs", "currentage",
            "ageatvisit", "ageatservice", "ageatadmission", "ageatencounter", "ageatdeath"),
    "HEALTH_PLAN": ("memberid", "membernumber", "subscriberid", "policynumber", "insuranceid", "healthplanid",
                    "beneficiaryid", "groupnumber"),
    "SSN": ("ssn", "socialsecuritynumber", "socialsecurity"),
    "ACCOUNT": ("account", "accountnumber", "acct", "accountno", "billingaccount"),
    "LICENSE": ("license", "licensenumber", "driverslicense", "npi", "dea"),
    "ID": ("encounterid", "visitid", "claimid", "claimnumber", "accessionnumber", "specimenid", "orderid"),
    "USERNAME": ("username", "userid", "login"),
    "URL": ("url", "website"),
    "IP": ("ip", "ipaddress"),
    "DEVICE": ("deviceid", "serialnumber", "deviceserial"),
    "VEHICLE": ("vin", "licenseplate", "plate"),
}
_BY_HEADER = {header: category for category, headers in _HEADER_CATEGORIES.items() for header in headers}
# The most cells one CSV file may have. Every cell becomes a unit that is detected, reviewed and
# checked again in the download; a larger export is split into smaller files first (D-31).
MAX_CELLS = 1_000_000
TOO_MANY_CELLS = (f"This file has more than {MAX_CELLS:,} cells, more than the app checks in one file. "
                  "Split it into smaller files.")
_DELIMITERS = ",;\t|"


def header_category(header: str) -> str | None:
    return _BY_HEADER.get(re.sub(r"[^a-z0-9]", "", header.casefold()))


def _delimiter(text: str) -> str:
    """The separator used most often in the first line, outside quotation marks; comma by default."""
    first = re.sub(r'"[^"]*"', "", text.split("\n", 1)[0])
    best = max(_DELIMITERS, key=first.count)
    return best if first.count(best) > first.count(",") else ","


class CsvAdapter:
    """Implements contracts.DocumentAdapter for .csv files."""

    source_type = "csv"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        text, warnings = decode(data)
        if text is None:
            inv.block(BINARY_CONTENT if b"\x00" in data else UNREADABLE_ENCODING)
            return inv.document()
        for warning in warnings:
            inv.warn(warning)
        rows: list[list[str]] = []
        cells = 0
        try:
            for row in csv.reader(io.StringIO(text, newline=""), delimiter=_delimiter(text)):
                cells += len(row)
                if cells > MAX_CELLS:
                    inv.block(TOO_MANY_CELLS)
                    return inv.document()
                rows.append(row)
        except csv.Error:
            inv.block("The rows and columns of this file could not be read.")
            return inv.document()
        categories = [header_category(cell) for cell in rows[0]] if rows else []
        for r, row in enumerate(rows):
            for c, cell in enumerate(row):
                category = categories[c] if r > 0 and c < len(categories) else None
                inv.add(cell, Locator("csv_cell", row=r, col=c), category=category)
        return inv.document()
