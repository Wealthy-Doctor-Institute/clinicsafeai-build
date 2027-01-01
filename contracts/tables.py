"""What the headers of a table say about its columns (contract 0.7.0, D-45).

Shared by the adapters (documents/), which set `ContentUnit.column_category` for known identifier
columns, and by the privacy engine (deid/), which plans every column of a table from its header:
a CSV file, a sheet of a workbook, a table in a Word file and a table found on a PDF page.

- `header_category(text)`: the identifier category a column header names ("Patient name" ->
  PATIENT, "MRN" -> MRN, "Date of birth" -> DATE), or None.
- `clinical_header(text)`: the header names clinical values (vital signs, lab results, doses):
  a value of such a column that has the shape of a measurement (`MEASURE`) is not an identifier.
- `number_pairs(text)`, `names_month(pair)`: "3/14" has that shape and can be a date. Which of the two it is, the
  header and the whole column say (`deid/columns.py`).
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

# Scores: joints, spine, lupus, skin, function; mood and memory; heart, brain, lungs, bone (D-66).
SCORE_HEADERS = frozenset({
    "das28", "das28crp", "das28esr", "das", "cdai", "sdai", "asdas", "basdai", "basfi", "sledai", "slicc", "bilag", "pasi", "haq",
    "haqdi", "mhaq", "rapid3", "vas", "swollenjoints", "tenderjoints", "swollenjointcount", "tenderjointcount", "jointcount",
    "phq2", "phq9", "gad7", "moca", "mmse", "gcs", "nihss", "nyha", "lvef", "ef", "fev1", "fvc", "dlco", "tscore", "zscore"})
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
    # laboratory values
    "crp", "hscrp", "esr", "ccp", "anticcp", "hba1c", "a1c", "glucose", "creatinine", "egfr", "gfr", "bun", "wbc", "rbc", "hgb", "hb",
    "hemoglobin", "haemoglobin", "hct", "hematocrit", "haematocrit", "plt", "platelets", "alt", "ast", "ggt", "albumin", "bilirubin",
    "ldl", "hdl", "triglycerides", "cholesterol", "inr", "tsh", "psa", "ferritin", "sodium", "potassium", "calcium", "uricacid", "vitd",
    "vitamind",
    # what a visit cost
    "copay", "coinsurance", "deductible", "balance", "charge", "charges", "amount", "paid", "totalpaid",
}) | SCORE_HEADERS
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
    """The identifier category a column header, a field label, a JSON key or a form field name names,
    in any writing ("Patient name", "patient_first_name", "emergencyContactName", "Pt First Nm",
    "contact[0]/name/given[0]"), or None. A label that can also name something else ("Name" over a
    drug list, "Mother" over a family history) gives None here: see `field_category` and
    `column_categories` (contract 0.10.0)."""
    exact = BY_HEADER.get(normalize_header(text))
    if exact is not None:
        return exact
    category, sure = field_category(text)
    return category if sure else None


# -- labels in any writing (contract 0.10.0) ----------------------------------------------------------
_HEADER_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
_EXPAND = {"nm": ["name"], "fname": ["first", "name"], "lname": ["last", "name"], "mname": ["middle", "name"],
           "fullname": ["full", "name"], "firstname": ["first", "name"], "lastname": ["last", "name"],
           "givenname": ["given", "name"], "familyname": ["family", "name"], "surname": ["surname", "name"],
           "nickname": ["nick", "name"], "pt": ["patient"], "pts": ["patient"], "dr": ["doctor"], "phys": ["physician"],
           "nok": ["kin"], "dob": ["dob"], "addr": ["address"], "tel": ["phone"], "telephone": ["phone"],
           "cellphone": ["phone"], "mobilephone": ["phone"], "emailaddress": ["email"], "zipcode": ["zip"],
           "postcode": ["zip"], "username": ["username"], "userid": ["username"], "emergencycontact": ["emergency", "contact"],
           "nextofkin": ["kin"], "caregiver": ["caregiver"], "referredby": ["referred"], "signedby": ["signed"]}
NAME_WORDS = frozenset({"name", "names", "first", "last", "given", "family", "middle", "maiden", "surname", "forename",
                        "full", "legal", "preferred", "nick", "alias", "aka", "initials"})
_PATIENT_ROLES = frozenset({"patient", "member", "subscriber", "insured", "client", "resident", "beneficiary", "enrollee",
                            "subject"})
# Roles whose value is a person whatever it looks like, and roles whose value may be something else
# ("Mother: breast cancer", "Interpreter: Spanish"): those count only when the value reads as a name.
_PERSON_ROLES = frozenset({"emergency", "kin", "guardian", "caregiver", "witness", "proxy", "poa", "guarantor",
                           "responsible", "accompanied", "adjuster", "attorney", "lawyer", "caseworker", "landlord",
                           "teacher"})
_WEAK_PERSON_ROLES = frozenset({"contact", "spouse", "partner", "husband", "wife", "mother", "father", "mom", "dad",
                                "parent", "sibling", "son", "daughter", "relative", "interpreter", "brother", "sister",
                                "informant", "historian"})
_ROLE_FILLER = frozenset({"by", "of", "the", "first", "second", "office", "research", "school", "defense", "claims",
                          "staff", "senior", "lead", "study", "registered", "clinical", "physician", "resident", "primary", "care",
                          "electronically", "case", "social", "contact", "on", "call",
                          "in", "charge", "assigned", "treating", "health", "legal", "party", "person", "general",
                          "family", "household"})
# A part of a name on its own may label something else ("Last: 3/14", "Family: supportive").
_LONE_NAME_PARTS = frozenset({"first", "last", "given", "family", "middle", "maiden", "full", "legal", "preferred"})
# "Last visit", "First dose", "Preferred pharmacy": beside another word, and with none that says "name", they are no part of one.
_SAYS_NAME = NAME_WORDS - _LONE_NAME_PARTS | {"maiden"}
_BESIDE_NAME_PARTS = frozenset({"mi", "m", "i", "init", "initial", "suffix", "prefix", "title", "jr", "or", "and"})
# Of those, the one that heads something else when nothing says "name" ("Legal: DUI 2019").
_HEADINGS = frozenset({"legal"})
_DOCTOR_ROLES = frozenset({"doctor", "physician", "provider", "pcp", "attending", "referring", "referred", "ordering",
                           "ordered", "prescriber", "prescribing", "clinician", "nurse", "rn", "np", "surgeon", "therapist",
                           "author", "signed", "signer", "cosigned", "cosigner", "reviewer", "reviewed", "dictated",
                           "transcribed", "practitioner", "generalpractitioner", "consultant", "consulting", "rendering",
                           "performer", "pharmacist", "midwife", "dentist", "psychiatrist", "psychologist", "counselor",
                           "counsellor", "requester", "recorder", "asserter", "attender", "manager", "worker",
                           "assistant", "assist", "asst", "anes", "anesth", "surg", "circulator", "scrub", "anesthesiologist", "anaesthetist", "anesthetist",
                           "crna", "scribe", "hospitalist", "pathologist", "radiologist", "cardiologist",
                           "oncologist", "neurologist", "nephrologist", "urologist", "endocrinologist", "pulmonologist",
                           "rheumatologist", "dermatologist", "gynecologist", "obstetrician", "pediatrician", "paediatrician",
                           "internist", "intensivist", "podiatrist", "optometrist", "ophthalmologist", "dietitian", "dietician",
                           "technologist", "technician", "endoscopist", "proceduralist", "operator", "presenter", "sonographer", "phlebotomist", "navigator", "coordinator", "examiner",
                           "evaluator", "supervising"})
# Words that make a label name a thing, not a person: "Drug name", "Test name", "Facility name".
NOT_PERSON_WORDS = frozenset({
    "drug", "drugs", "medication", "medications", "med", "meds", "medicine", "test", "tests", "lab", "labs", "product",
    "brand", "generic", "file", "user", "login", "facility", "clinic", "practice", "hospital", "pharmacy", "insurance",
    "insurer", "plan", "payer", "payor", "carrier", "company", "employer", "organization", "organisation", "org",
    "study", "protocol", "procedure", "device", "program", "programme", "sheet", "field", "column", "document", "report",
    "specimen", "organism", "vaccine", "manufacturer", "diagnosis", "problem", "allergy", "allergen", "condition", "code",
    "unit", "department", "dept", "ward", "location", "site", "room", "bed", "service", "team", "group", "list", "form",
    "template", "order", "item", "category", "type", "class", "project", "task", "event", "tag", "label", "title",
    "street", "city", "county", "state", "country", "town", "school", "image", "photo", "picture", "attachment",
    "panel", "assay", "analyte", "component", "result", "results", "pathogen", "virus", "bacteria", "species", "gene",
    "variant", "coding", "valueset", "system", "display_name", "resource", "resourcetype", "language"})
# Labels naming other identifiers, by the first word found (checked before names: "Mother DOB" is a date).
_OTHER_WORDS: tuple[tuple[str, frozenset[str]], ...] = (
    ("IP", frozenset({"ip"})),
    ("EMAIL", frozenset({"email"})),
    ("URL", frozenset({"url", "website", "web"})),
    ("FAX", frozenset({"fax"})),
    ("PHONE", frozenset({"phone", "mobile"})),
    ("SSN", frozenset({"ssn"})),
    ("MRN", frozenset({"mrn"})),
    ("DATE", frozenset({"dob", "birth", "birthdate", "birthday", "date", "dod", "death"})),
    ("ZIP", frozenset({"zip", "postal"})),
    ("CITY", frozenset({"city", "town"})),
    ("STREET", frozenset({"address", "street"})),
    ("AGE", frozenset({"age"})),
    ("USERNAME", frozenset({"username"})),
)
# Words that make a label name a kind or a count of something, not one person's value.
_ABOUT_A_KIND = frozenset({"bucket", "buckets", "group", "range", "band", "bracket", "category", "type", "count", "total",
                           "flag", "status", "format", "source", "method", "verified", "consent", "preference",
                           "preferred_method", "missing", "valid", "invalid", "changed", "updated", "unknown"})
# FHIR: the parts of a HumanName, and the references whose display text is a person's name.
_NAME_PARTS = frozenset({"given", "family", "prefix", "suffix", "text"})
_REFERENCE_DOCTOR = frozenset({"generalpractitioner", "performer", "author", "requester", "recorder", "asserter",
                               "practitioner", "attender", "participant", "individual", "careprovider", "referrer",
                               "prescriber", "enterer", "verifier", "authenticator", "legalauthenticator"})
_REFERENCE_PATIENT = frozenset({"subject", "patient", "beneficiary", "policyholder", "subscriber"})


def header_words(text: str) -> list[str]:
    """The words of a label in any writing, lower case, common short forms spelled out:
    "emergencyContactName" -> emergency contact name; "pt_first_nm" -> patient first name."""
    out: list[str] = []
    for word in _HEADER_WORD.findall(text or ""):
        word = word.lower()
        out.extend(_EXPAND.get(word, [word]))
    joined = []
    for word in out:                                       # "e mail" -> email, "zip code" -> zip
        if joined and joined[-1] == "e" and word == "mail":
            joined[-1] = "email"
        elif joined and joined[-1] in ("zip", "postal") and word == "code":
            continue
        elif joined and joined[-1] == "social" and word == "security":
            joined[-1] = "ssn"
        elif joined and joined[-1] == "medical" and word == "record":
            joined[-1] = "mrn"
        elif joined and joined[-1] == "next" and word == "of":
            continue
        elif joined and joined[-1] == "next" and word == "kin":
            joined[-1] = "kin"
        elif joined and joined[-1] == "cell" and word in ("phone", "number", "no", "num"):
            joined[-1] = "phone"
        else:
            joined.append(word)
    if joined == ["cell"]:
        joined = ["phone"]
    return joined


def field_category(label: str) -> tuple[str | None, bool]:
    """(category, sure) for a label of a person or another identifier, in any writing; a JSON path
    ("contact[0]/name/given[0]") is read by its last keys, FHIR names and references included.
    `sure` is False for labels that may name something else ("Name", "Contact", "Mother",
    "Interpreter"): their value counts only when it reads as a name (`name_shaped`)."""
    segments = [seg for seg in re.split(r"[/]", re.sub(r"\[\d+\]", "", label or "")) if seg.strip()]
    if not segments:
        return None, False
    if len(segments) > 1:
        keys = [normalize_header(seg) for seg in segments]
        last, parents = keys[-1], keys[:-1]
        if last in _NAME_PARTS and "name" in parents:     # FHIR HumanName
            owner = parents[:parents.index("name")] or parents
            return _role_category(set(owner), default="PATIENT"), True
        if last == "display" and parents:
            if parents[-1] in _REFERENCE_DOCTOR:
                return "DOCTOR", True
            if parents[-1] in _REFERENCE_PATIENT:
                return "PATIENT", True
        category, sure = field_category(segments[-1])
        if category is None and set(header_words(segments[-1])) <= NAME_WORDS:
            parent, _ = field_category(segments[-2] + " name")   # "emergencyContact/name"
            if parent is not None:
                return parent, True
        if category in _NAME_CATEGORIES and not sure and len(segments) > 1:
            parent = _role_category(set(header_words(segments[-2])), default=None)
            if parent is not None:
                return parent, True
            if set(header_words(segments[-2])) & NOT_PERSON_WORDS:
                return None, False
        return category, sure
    words = header_words(segments[0])
    if not words or len(words) > 8:
        return None, False
    if set(words) & NOT_PERSON_WORDS:
        return None, False
    found = set(words)
    if found & _ABOUT_A_KIND:
        return None, False                                 # "age_bucket", "phone_type", "date_range": no value of one
    for category, keys in _OTHER_WORDS:
        if found & keys:
            if category == "STREET" and found & {"email", "ip", "web"}:
                continue
            return category, True
    if found & {"id", "number", "no", "num", "ref", "reference", "identifier"}:
        return ("MRN", True) if found & _PATIENT_ROLES else (None, False)
    named = bool(found & NAME_WORDS)
    role = _role_category(found, default=None)
    if found & _LONE_NAME_PARTS and not found & _SAYS_NAME:
        roles = _PERSON_ROLES | _DOCTOR_ROLES | _PATIENT_ROLES | _WEAK_PERSON_ROLES - {"contact"} | _ROLE_FILLER - {"contact"}
        if any(word.isalpha() for word in found - NAME_WORDS - roles - _BESIDE_NAME_PARTS):
            return role or "PATIENT", False                # a person only when the value reads as a name
    if found == {"subject"}:
        return None, False                                 # "Subject: refill question": a message, not a person
    if found <= {"patient", "client", "subject", "member", "resident"}:
        return "PATIENT", False                            # "Patient: seen and examined"
    if found <= {"signed", "signature", "author"}:
        return "PERSON", False                             # "Signed:" the patient, or a clinician
    if found <= _WEAK_PERSON_ROLES | {"by"} and not named:
        return "PERSON", False                             # "Mother: breast cancer", "Interpreter: Spanish"
    # A role names a person's column only on its own or with "name": "Attending", "Referred by", "Next of
    # kin", "Primary care physician"; "patient_balance", "provider_type", "nurse_station" are no names.
    roles_only = found <= (_PERSON_ROLES | _DOCTOR_ROLES | _PATIENT_ROLES | _ROLE_FILLER)
    if role is not None and (named or roles_only) and found & (_PERSON_ROLES | _DOCTOR_ROLES | _PATIENT_ROLES | {"contact"}):
        return role, True
    if named:
        if found <= _HEADINGS:
            return None, False
        if found <= {"name", "names", "full"} or found <= _LONE_NAME_PARTS:
            return "PATIENT", False                        # "Name": a person, or a drug, a test...
        return ("PATIENT", True) if role is None else (role, True)
    return None, False


_NAME_CATEGORIES = ("PATIENT", "PERSON", "DOCTOR")


def _role_category(words: set[str], default: str | None) -> str | None:
    if words & (_PERSON_ROLES | _WEAK_PERSON_ROLES):
        return "PERSON"
    if words & _DOCTOR_ROLES:
        return "DOCTOR"
    if words & _PATIENT_ROLES:
        return "PATIENT"
    return default


# Values that follow a person's label but are not a name.
NOT_NAME_VALUES = frozenset({
    "none", "n/a", "na", "nil", "unknown", "unk", "self", "same", "patient", "pt", "declined", "refused", "deceased",
    "alive", "living", "died", "dead", "healthy", "well", "pending", "tbd", "yes", "no", "see", "not", "on", "as",
    "per", "by", "via", "the", "a", "an", "his", "her", "their", "mother", "father", "mom", "dad", "wife", "husband",
    "spouse", "partner", "son", "daughter", "sister", "brother", "parent", "parents", "child", "children", "friend",
    "neighbor", "neighbour", "caregiver", "guardian", "aunt", "uncle", "niece", "nephew", "grandmother", "grandfather",
    "cousin", "family", "staff", "team", "nursing", "office", "desk", "phone", "cell", "home", "work", "email",
    "english", "spanish", "french", "mandarin", "cantonese", "chinese", "vietnamese", "arabic", "russian",
    "portuguese", "haitian", "creole", "korean", "japanese", "tagalog", "hindi", "urdu", "punjabi", "bengali",
    "polish", "italian", "german", "somali", "amharic", "farsi", "persian", "turkish", "asl", "sign", "language",
    "interpreter", "cancer", "htn", "hypertension", "diabetes", "dm", "cad", "mi", "cva", "stroke", "copd", "asthma",
    "adopted", "a&w", "aw", "history", "hx", "negative", "positive", "noncontributory", "unremarkable", "md", "do", "rn",
    "np", "pa", "dr", "mr", "mrs", "ms", "on-call", "oncall", "covering", "resident", "fellow", "intern", "attending",
    "nurse", "unassigned", "none.", "nka", "nkda", "reliable", "unreliable",
    "supportive", "involved", "present", "absent", "available", "unavailable", "notified", "aware", "updated",
    "informed", "consented", "bedside", "chart", "records", "ems", "police", "sw", "cm", "pcp", "er", "ed", "icu"})
_RELATIONS = frozenset({"son", "daughter", "wife", "husband", "spouse", "partner", "mother", "father", "mom", "dad",
                        "sister", "brother", "parent", "guardian", "caregiver", "friend", "neighbor", "neighbour",
                        "aunt", "uncle", "niece", "nephew", "grandson", "granddaughter", "grandmother", "grandfather",
                        "self", "patient"})
# Small words that no name written in lower case holds ("question about my meds").
_SMALL_WORDS = frozenset({"about", "after", "and", "are", "at", "be", "been", "before", "but", "can", "did", "does", "for", "from",
                          "has", "have", "if", "in", "is", "it", "my", "of", "or", "our", "please", "question", "refill", "request",
                          "since", "that", "their", "this", "until", "was", "we", "were", "with", "without", "you", "your"})
_VALUE_TOKEN = re.compile(r"[^\W\d_][\w'’.-]*")


def name_shaped(value: str) -> bool:
    """A value that reads as a person's name in any casing: one to four words of letters ("will walker",
    "MAY STONE", "Turner, Grace", "O'Neil-Watkins"), no digit, none of them a word that is not a name. A
    relation in brackets after it is allowed ("bill price (son)")."""
    text = re.sub(r"[ \t]*\((?:" + "|".join(sorted(_RELATIONS)) + r")\)[ \t]*$", "", (value or "").strip(), flags=re.I)
    text = text.strip().strip(".,;:")
    if not text or len(text) > 60 or re.search(r"\d|@|/|\\|[(){}\[\]<>=+*#%$&|]", text):
        return False
    written = [w.strip(".'’-") for w in re.split(r"[\s,]+", text) if w.strip(".'’-")]
    # "Karen A Kowalski": one capital between two names is an initial, unless all is in capitals ("NEEDS A REFILL").
    words = [w.lower() for n, w in enumerate(written) if not (0 < n < len(written) - 1 and len(w) == 1 and w.isupper() and not text.isupper())]
    if not 1 <= len(words) <= 4 or len(_VALUE_TOKEN.findall(text)) != len(written):
        return False
    if text == text.lower() and any(w in _SMALL_WORDS for w in words):
        return False
    return not any(w in NOT_NAME_VALUES for w in words)


def names_in_any_case(values: list[str]) -> bool:
    """Most values of a column read as names in any casing (`name_shaped`) and are not one repeated word."""
    filled = [v.strip() for v in values if v and v.strip()]
    if not filled:
        return False
    shaped = [v for v in filled if name_shaped(v)]
    return len(shaped) * 2 >= len(filled) and (len({v.lower() for v in shaped}) > 1 or len(filled) == 1)


# Columns that show a table is about people: their identifiers, sex, date of birth.
_PERSON_CONTEXT = frozenset({"MRN", "SSN", "PHONE", "EMAIL", "STREET", "ZIP", "CITY", "AGE", "HEALTH_PLAN", "ACCOUNT"})
_PERSON_CONTEXT_HEADERS = frozenset({"dob", "dateofbirth", "birthdate", "birthday", "sex", "gender", "race",
                                     "ethnicity", "maritalstatus", "patientid", "mrn"})


def column_texts(rows: dict[int, dict[int, str]], after: int) -> dict[int, list[str]]:
    """The filled cells of each column below row `after`, top to bottom; `rows` maps row number to
    {column: text}. Every column up to the last filled one is there. One pass over the cells: one
    pass for each column made a sheet with a stray value far to the right slow (D-56)."""
    width = max((c for row in rows.values() for c in row), default=-1) + 1
    below: dict[int, list[str]] = {c: [] for c in range(width)}
    for r, row in rows.items():
        if r > after:
            for c, text in row.items():
                below[c].append(text)
    return below


def column_categories(headers: list[str], values: dict[int, list[str]]) -> dict[int, str | None]:
    """The category of each column of one table, from its header, the table's other headers and the
    column's values (contract 0.10.0). A header that names a person surely ("First name",
    "emergencyContactName") gives that category whatever the values' casing. One that may name
    something else ("Name", "Contact", "Mother") does so when the table is about people (another
    column holds a record number, a date of birth, a phone number...) and its values read as names in
    any casing; in a table of clinical values (dose, route, result) it never does; otherwise only when
    its values look like names written with capitals."""
    out: dict[int, str | None] = {}
    sure: dict[int, bool] = {}
    for col, header in enumerate(headers):
        exact = BY_HEADER.get(normalize_header(header))
        if exact is not None and normalize_header(header) not in AMBIGUOUS_NAME_HEADERS:
            out[col], sure[col] = exact, True
        else:
            category, certain = field_category(header)
            if exact is not None:
                category, certain = exact, False
            out[col], sure[col] = category, certain
    person = any(out.get(c) in _PERSON_CONTEXT | set(_NAME_CATEGORIES) and sure.get(c) for c in out) or any(
        normalize_header(h) in _PERSON_CONTEXT_HEADERS for h in headers)
    # "First" beside "Last": the two parts of a name, in a table that says nothing else about people too.
    parts = {word for h in headers for word in [normalize_header(h)] if word in ("first", "last")}
    clinical = any(clinical_header(h) for h in headers)
    for col, category in list(out.items()):
        if category is None or sure[col]:
            continue
        column = values.get(col, [])
        if (person or len(parts) == 2 and normalize_header(headers[col]) in _LONE_NAME_PARTS) and names_in_any_case(column):
            continue
        if clinical and not person:
            out[col] = None
        elif not looks_like_names(column):
            out[col] = None
    return out


def field_label_before(text: str) -> str | None:
    """The category of a person's label right before a value ("Emergency contact: ", "patient/firstName: ",
    "NOK - "), or None."""
    match = _LABEL_BEFORE.search(text[-90:] if text else "")
    if not match:
        return None
    category, _ = field_category(match.group("label"))
    return category if category in _NAME_CATEGORIES else None


_LABEL_BEFORE = re.compile(r"(?:^|\n|[\t|;]|\s{2})[ \t]*(?P<label>[^\W\d_][\w /&'’()#.\[\]-]{0,60}?)[ \t]*(?:[:=]|\s-)[ \t]*"
                           r"(?:(?:Dr|Mr|Mrs|Ms|Miss|Mx)\.?[ \t]+)?$")


_POWER = r"(?:[x×]?\s*10\s*[\^*]?\s*\d+\s*/?\s*)?"                              # "WBC 10^3/uL"
_HEADER_UNIT = re.compile(rf"\s*(?:[\[(]\s*{_POWER}(?:[uµ]L|{_UNIT}){_PER}\s*[\])]|\s{_POWER}(?:[uµ]L|{_UNIT}){_PER})\s*$")


def _clinical_key(text: str) -> str | None:
    """The clinical header a text is, without its unit ("CRP (mg/L)", "Weight kg"), or None."""
    keys = (normalize_header(text), normalize_header(_HEADER_UNIT.sub("", text or "")))
    return next((key for key in keys if key in CLINICAL_HEADERS), None)


def clinical_header(text: str) -> bool:
    """The header names clinical values whose measurements are not identifiers."""
    key = _clinical_key(text)
    return key is not None and key not in FREE_TEXT_HEADERS


def measure_like(text: str) -> bool:
    """A measurement or lab value. Five or more digits in a row are never one here: they can be a
    record number, a phone number or a ZIP code, so such a cell is checked like any other."""
    return bool(MEASURE.match(text or "")) and not re.search(r"\d{5,}", text)


# Two numbers with a sign between them, and a cell that holds nothing else: "3/14", "~11-02", "2024-03", "3/14, 3/21",
# "11-02 to 11-09". "14.03" and "0314" can be dates too, but only where the column is about dates (`names_month`).
_SLASHES, _DASHES = "/\u2044\u2215\uff0f", "\\-\u2010-\u2015\u2212"
_PAIR = rf"(\d{{1,4}})[ \t]?([{_SLASHES}{_DASHES}])[ \t]?(\d{{1,4}})"
_JOIN = r"(?:\s*(?:[,;&]|and|to|thru|through|until|till)\s*|\s+[\-\u2013]\s+|\s+)"
_PAIRS_ONLY = re.compile(rf"(?i)[\s~<>=\u2264\u2265(]*{_PAIR}(?:{_JOIN}{_PAIR})*[\s)?*+.]*")
_DOTTED = re.compile(r"\s*(?:(\d{1,2})\.(\d{2})\.?|(\d{1,2})\.(\d)\.|(\d{1,2})\.(\d{4}))\s*")
_COMPACT = re.compile(r"\s*(?!(?:19|20)\d\d)(\d\d)(\d\d)\s*")
Pair = tuple[str, str, str]                    # the numbers as written, and "/", "-", "." or "" between them


def number_pairs(text: str) -> tuple[Pair, ...]:
    """
    The pairs of numbers a cell holds, when it holds nothing else.

    Args:
        text (str): The cell, as written.

    Returns:
        tuple[Pair, ...]: ("3", "/", "14") for "3/14", two pairs for "11-02 to 11-09"; empty for "7.4", "3/14/24",
            "128/82 mmHg" or words.
    """
    text = text or ""
    if _PAIRS_ONLY.fullmatch(text):
        return tuple((m[1], "/" if m[2] in _SLASHES else "-", m[3]) for m in re.finditer(_PAIR, text))
    if match := _DOTTED.fullmatch(text):
        first, second = (part for part in match.groups() if part)
        return ((first, ".", second),)
    if match := _COMPACT.fullmatch(text):
        return ((match[1], "", match[2]),)
    return ()


def pair_spans(text: str) -> list[tuple[int, int]]:
    """Where each date of a cell that lists several stands ("2023-11 to 2024-02"), so that each keeps its year; else empty."""
    return [m.span() for m in re.finditer(_PAIR, text)] if len(number_pairs(text)) > 1 else []


def has_year(pair: Pair) -> bool:
    """A year with a month ("2024-03", "3/2024"): a date wherever it stands."""
    year, month = (pair[0], pair[2]) if len(pair[0]) == 4 else (pair[2], pair[0])
    return len(year) == 4 and len(month) <= 2 and 1900 <= int(year) <= 2099 and 1 <= int(month) <= 12


def names_month(pair: Pair, event: bool = False) -> bool:
    """
    Whether a pair of numbers can be a date that names its month, which Safe Harbor does not let stay.

    Args:
        pair (Pair): The pair (`number_pairs`).
        event (bool): It stands where a date is expected ("Started"): "12/99", "14.03" and "0314" are then dates too.

    Returns:
        bool: True for "3/14", "14/3", "11-02" and "2024-03"; False for "120/80" and "28/30".
    """
    first, sign, second = pair
    if has_year(pair):
        return True
    if max(len(first), len(second)) > 2 or sign in (".", "") and not event:
        return False
    a, b = int(first), int(second)
    if 1 <= a <= 12 and 1 <= b <= 31 or 1 <= b <= 12 and 1 <= a <= 31:
        return True
    return event and sign in ("/", "-") and (1 <= a <= 12 and len(second) == 2 or 1 <= b <= 12 and len(first) == 2)


_LABEL = re.compile(r"^[^\W\d_][\w '’/&().#%+^-]*$")


def label_like(text: str) -> bool:
    """A header cell: a short label, not a value. Words, at most six of them and 40 characters,
    starting with a letter; a number is allowed only after a word ("Address 2", "Test 1")."""
    text = (text or "").strip().rstrip(":")
    if not text or len(text) > 40 or len(text.split()) > 6:
        return False
    return bool(_LABEL.match(text))


def known_header(text: str) -> bool:
    return header_category(text) is not None or _clinical_key(text) is not None


MAX_TITLE_ROWS = 10
# Headers of the second column of a form ("Field | Value"): beside them the first column still holds labels.
_VALUE_HEADERS = frozenset({"value", "values", "result", "results"})


def label_columns(rows: dict[int, dict[int, str]]) -> set[int]:
    """The columns that hold the names of a table's rows, not values: a form ("Patient name | ...", "MRN | ..."), with
    one or more labels on a line, or a flowsheet with its dates or patients across the top. Empty for a table with its
    names on top. Such a column begins at the table's left edge, most of its cells are headers this module knows, and
    the top row names no other column. Each label then says what stands to its right on its own row."""
    texts = {r: {c: t.strip() for c, t in row.items() if t and t.strip()} for r, row in rows.items()}
    texts = {r: row for r, row in texts.items() if row}
    if not texts or max(len(row) for row in texts.values()) < 2:
        return set()
    cells: dict[int, list[str]] = {}
    for r in sorted(texts):
        for c, text in texts[r].items():
            cells.setdefault(c, []).append(text)
    found, kinds = set(), {}
    for c, column in cells.items():
        known = [t for t in column if len(t) <= 40 and known_header(t)]
        kinds[c] = {header_category(t) for t in known} - {None}
        names = {normalize_header(t) for t in known}
        if len(known) * 2 >= len(column) and len(names) * 2 >= len(known) and (
                len(names) >= 2 or known and all(t.endswith(":") for t in column)):
            found.add(c)
    left = min(cells)
    if left not in found:
        return set()
    top = find_header_row(texts)
    top = texts[min(texts) if top is None else top]
    others = {normalize_header(t) for c, t in top.items() if c not in found and known_header(t) and not t.endswith(":")}
    if others and all(label_like(t) for t in top.values()) and not (others <= _VALUE_HEADERS and len(kinds[left]) >= 2):
        return set()
    return found


def row_labels(cells: list[tuple[int, str]], beside: set[int]) -> list[bool]:
    """Which filled cells of one row (column, text; left to right) name what stands to their right, in a table with
    its labels down the side: the first, one in a column of labels, one with a colon, and an identifier's name between
    two values ("Name | Lena Hart | MRN | 4182"; the surname in "Name | Street" is a value)."""
    out: list[bool] = []
    for i, (col, text) in enumerate(cells):
        text = text.strip()
        out.append(i == 0 or known_header(text) and (
            col in beside or text.endswith(":") or not out[-1] and i + 1 < len(cells) and header_category(text) is not None))
    return out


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
