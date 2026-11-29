"""Canonical PHI taxonomy and mappings.

Every engine (regex rules, spaCy, GLiNER2, NVIDIA GLiNER-PII, Azure AHDS) emits its own
labels. They are normalized to one canonical set so that spans can be merged, scored,
and transformed consistently.

Safe Harbor references are to 45 CFR 164.514(b)(2)(i)(A)-(R), as quoted in the HHS OCR
"Guidance Regarding Methods for De-identification of Protected Health Information" (2012).
"""

from __future__ import annotations

# Canonical entity -> HIPAA Safe Harbor identifier letter (None = not one of the 18,
# but redacted by default because it can narrow identity, e.g., hospital name).
SAFE_HARBOR_CATEGORY: dict[str, str | None] = {
    "PATIENT": "A",
    "DOCTOR": "A",
    "PERSON": "A",
    "STREET": "B",
    "CITY": "B",
    "ZIP": "B",
    "LOCATION": "B",
    "HOSPITAL": "B",       # facility name implies a geographic subdivision smaller than a state
    "DATE": "C",
    "AGE": "C",            # only ages over 89 are identifiers
    "PHONE": "D",
    "FAX": "E",
    "EMAIL": "F",
    "SSN": "G",
    "MRN": "H",
    "HEALTH_PLAN": "I",
    "ACCOUNT": "J",
    "LICENSE": "K",
    "VEHICLE": "L",
    "DEVICE": "M",
    "URL": "N",
    "IP": "O",
    "BIOMETRIC": "P",
    "ID": "R",
    "USERNAME": "R",
    "ORGANIZATION": None,
    "STATE": None,         # a state is permitted under Safe Harbor
    "COUNTRY": None,
    "PROFESSION": None,
}

CANONICAL = tuple(SAFE_HARBOR_CATEGORY)

# Entities kept by default in Safe Harbor mode because the rule permits them.
SAFE_HARBOR_PERMITTED = {"STATE", "COUNTRY", "PROFESSION"}

# Priority used when overlapping spans of different types are merged (higher wins).
TYPE_PRIORITY = {
    "SSN": 100, "MRN": 95, "HEALTH_PLAN": 94, "ACCOUNT": 93, "LICENSE": 92,
    "DEVICE": 91, "VEHICLE": 90, "EMAIL": 89, "URL": 88, "IP": 87, "FAX": 86,
    "PHONE": 85, "DATE": 80, "AGE": 79, "ZIP": 78, "STREET": 77, "PATIENT": 70,
    "DOCTOR": 69, "PERSON": 68, "HOSPITAL": 60, "CITY": 59, "LOCATION": 58,
    "ORGANIZATION": 50, "USERNAME": 49, "ID": 45, "STATE": 20, "COUNTRY": 19,
    "PROFESSION": 10, "BIOMETRIC": 5,
}

# ---------------------------------------------------------------------------
# Engine label maps
# ---------------------------------------------------------------------------

# Natural-language labels passed to GLiNER-family models (zero-shot prompts) and the
# canonical type each one maps to.
GLINER_LABELS: dict[str, str] = {
    "patient name": "PATIENT",
    "doctor name": "DOCTOR",
    "person name": "PERSON",
    "date": "DATE",
    "date of birth": "DATE",
    "age": "AGE",
    "phone number": "PHONE",
    "fax number": "FAX",
    "email address": "EMAIL",
    "social security number": "SSN",
    "medical record number": "MRN",
    "health insurance member id": "HEALTH_PLAN",
    "account number": "ACCOUNT",
    "license number": "LICENSE",
    "vehicle license plate": "VEHICLE",
    "device serial number": "DEVICE",
    "url": "URL",
    "ip address": "IP",
    "street address": "STREET",
    "city": "CITY",
    "state": "STATE",
    "zip code": "ZIP",
    "hospital or clinic name": "HOSPITAL",
    "organization": "ORGANIZATION",
    "employer": "ORGANIZATION",
}

# Presidio built-in and spaCy entity names -> canonical.
PRESIDIO_MAP: dict[str, str] = {
    "PERSON": "PERSON",
    "PHONE_NUMBER": "PHONE",
    "EMAIL_ADDRESS": "EMAIL",
    "US_SSN": "SSN",
    "URL": "URL",
    "IP_ADDRESS": "IP",
    "DATE_TIME": "DATE",
    "LOCATION": "LOCATION",
    "GPE": "CITY",
    "LOC": "LOCATION",
    "FAC": "HOSPITAL",
    "ORG": "ORGANIZATION",
    "NRP": None,
    "US_DRIVER_LICENSE": "LICENSE",
    "US_PASSPORT": "ID",
    "US_BANK_NUMBER": "ACCOUNT",
    "US_ITIN": "ID",
    "CREDIT_CARD": "ACCOUNT",
    "IBAN_CODE": "ACCOUNT",
    "MEDICAL_LICENSE": "LICENSE",
}

# Azure Health Data Services PhiCategory values (upper-cased by Presidio's
# AzureHealthDeidRecognizer, e.g. "MedicalRecord" -> "MEDICALRECORD") -> canonical.
AHDS_MAP: dict[str, str] = {
    "PATIENT": "PATIENT", "DOCTOR": "DOCTOR", "AGE": "AGE", "DATE": "DATE",
    "PHONE": "PHONE", "FAX": "FAX", "EMAIL": "EMAIL", "SOCIALSECURITY": "SSN",
    "MEDICALRECORD": "MRN", "HEALTHPLAN": "HEALTH_PLAN", "ACCOUNT": "ACCOUNT",
    "LICENSE": "LICENSE", "VEHICLE": "VEHICLE", "DEVICE": "DEVICE", "URL": "URL",
    "IPADDRESS": "IP", "BIOID": "BIOMETRIC", "IDNUM": "ID", "USERNAME": "USERNAME",
    "STREET": "STREET", "CITY": "CITY", "STATE": "STATE", "ZIP": "ZIP",
    "COUNTRYORREGION": "COUNTRY", "LOCATIONOTHER": "LOCATION", "HOSPITAL": "HOSPITAL",
    "ORGANIZATION": "ORGANIZATION", "PROFESSION": "PROFESSION", "UNKNOWN": "ID",
}


# OpenMed PII model labels (OpenMed-PII-SuperClinical family, 54 labels) -> canonical.
# None = not a Safe Harbor identifier and left in place (e.g., gender, blood type) or not
# patient data at all (passwords, API keys). Sensitive attributes such as race or religion are
# not among the 18 identifiers; they are left in place and flagged by the review step instead.
OPENMED_MAP: dict[str, str | None] = {
    "first_name": "PERSON", "last_name": "PERSON", "middle_name": "PERSON", "name": "PERSON",
    "age": "AGE", "date": "DATE", "date_of_birth": "DATE", "date_time": "DATE", "time": "DATE",
    "medical_record_number": "MRN", "health_plan_beneficiary_number": "HEALTH_PLAN",
    "account_number": "ACCOUNT", "bank_routing_number": "ACCOUNT", "credit_debit_card": "ACCOUNT",
    "certificate_license_number": "LICENSE", "npi": "LICENSE", "ssn": "SSN", "tax_id": "ID",
    "customer_id": "ID", "employee_id": "ID", "unique_id": "ID", "pin": "ID",
    "device_identifier": "DEVICE", "license_plate": "VEHICLE", "vehicle_identifier": "VEHICLE",
    "email": "EMAIL", "phone_number": "PHONE", "fax_number": "FAX", "url": "URL",
    "ipv4": "IP", "ipv6": "IP", "mac_address": "ID", "user_name": "USERNAME",
    "street_address": "STREET", "city": "CITY", "county": "LOCATION", "coordinate": "LOCATION",
    "state": "STATE", "country": "COUNTRY", "postcode": "ZIP", "company_name": "ORGANIZATION",
    "biometric_identifier": "BIOMETRIC", "occupation": "PROFESSION",
    "gender": None, "race_ethnicity": None, "religious_belief": None, "political_view": None,
    "sexuality": None, "language": None, "education_level": None, "employment_status": None,
    "blood_type": None, "api_key": None, "password": None, "http_cookie": None, "cvv": None,
    "swift_bic": None,
}
SENSITIVE_ATTRIBUTE_LABELS = {"race_ethnicity", "religious_belief", "political_view", "sexuality"}


def to_canonical(label: str) -> str | None:
    """Map any engine label to the canonical taxonomy (None = discard)."""
    if label in SAFE_HARBOR_CATEGORY:
        return label
    if label in PRESIDIO_MAP:
        return PRESIDIO_MAP[label]
    key = label.upper().replace("_", "")
    if key in AHDS_MAP:
        return AHDS_MAP[key]
    if label.lower() in GLINER_LABELS:
        return GLINER_LABELS[label.lower()]
    return None


# HHS OCR guidance (2012), section 3.1: three-digit ZIP areas with 20,000 or fewer
# persons per the 2000 Census. These must be recoded to 000. HHS states this list must
# not be relied on when more current Census data has been published; refresh it before
# production use.
RESTRICTED_ZIP3 = frozenset({
    "036", "059", "063", "102", "203", "556", "692", "790", "821", "823",
    "830", "831", "878", "879", "884", "890", "893",
})


# Payers whose brand reads as a person's name to the models ("Oscar", "Molina", "Kaiser
# Permanente"). In an operational CSV column (payer, insurer, carrier) a model name hit that is
# exactly one of these is the payer, not a person (D-31). Elsewhere these are names like any other.
PAYER_NAMES = frozenset(name.casefold() for name in (
    "Aetna", "Anthem", "Cigna", "Humana", "Kaiser", "Kaiser Permanente", "Molina", "Oscar", "Centene",
    "Ambetter", "WellCare", "Tricare", "Medicare", "Medicaid", "Medi-Cal", "UnitedHealthcare",
    "United Healthcare", "Highmark", "Wellmark", "Premera", "Regence", "Optum", "Magellan", "Caremore",
    "Health Net", "Clover", "Devoted", "Alignment", "Geisinger", "Harvard Pilgrim", "Tufts",
))


# Common clinical abbreviations and section headings (decision D-21). A model sometimes tags them as
# an organization or a name ("HPI", "CBC"); replacing them takes clinical meaning out of the file
# without protecting anyone, so a span that is exactly one of these is not a candidate. Two-letter
# abbreviations are left out because they can be someone's initials, eponyms (Heberden, Baker)
# because they are surnames, and state codes because the state is kept anyway.
CLINICAL_TERMS = frozenset({
    # section headings
    "HPI", "ROS", "PMH", "PSH", "FHx", "SHx", "A/P", "Assessment", "Plan", "Assessment and Plan",
    "Impression", "History", "Chief Complaint", "Review of Systems", "Physical Exam", "Exam", "Labs",
    "Medications", "Allergies", "Vitals", "Progress Note", "Follow-up", "Rheumatology", "Cardiology",
    "Dermatology", "Neurology", "Oncology", "Nephrology", "Endocrinology", "Gastroenterology",
    "Pulmonology", "Internal Medicine", "Family Medicine", "Primary Care",
    # laboratory and imaging
    "CBC", "CMP", "BMP", "ESR", "CRP", "TSH", "INR", "PTT", "BUN", "HbA1c", "A1c", "LDL", "HDL",
    "ALT", "AST", "ANA", "Anti-CCP", "CCP", "HLA-B27", "MRI", "ECG", "EKG", "CXR", "DEXA", "EMG", "EEG",
    "Echo", "Ultrasound",
    # conditions and drug classes
    "SLE", "COPD", "CHF", "CAD", "CKD", "HTN", "GERD", "UTI", "DVT", "AFib", "TIA", "IBD", "DMARD",
    "DMARDs", "NSAID", "NSAIDs", "TNF", "JAK", "PPI", "SSRI",
    # dosing and care settings
    "PRN", "BID", "TID", "QID", "QHS", "SubQ", "ICU", "PCP",
})
