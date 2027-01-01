"""Canonical PHI taxonomy and mappings.

Every engine (regex rules, spaCy, GLiNER2, NVIDIA GLiNER-PII, Azure AHDS) emits its own
labels. They are normalized to one canonical set so that spans can be merged, scored,
and transformed consistently.

Safe Harbor references are to 45 CFR 164.514(b)(2)(i)(A)-(R), as quoted in the HHS OCR
"Guidance Regarding Methods for De-identification of Protected Health Information" (2012).
"""

from __future__ import annotations

import re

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
    "WORDING": None,       # the reviewer's own wording (contract 0.8.0, D-46): never detected
}

CANONICAL = tuple(c for c in SAFE_HARBOR_CATEGORY if c != "WORDING")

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


# Three-digit ZIP areas that are recoded to 000 (Safe Harbor, 45 CFR 164.514(b)(2)(i)(B)): those with 20,000 or fewer
# people by the current census. HHS's printed list goes by the census of 2000 and says to use newer figures once they are
# out. These are the 2020 Census's, from its Demographic and Housing Characteristics File (P1, summary level 860), added
# up by the first three digits; tests/fixtures/census has the figures and a test makes the list again from them (D-73).
_FEW_PEOPLE = "036 059 102 202 203 204 205 369 556 692 753 772 821 823 878 879 884 893"
# First digits no census area has: military post, single organisations, not in use. Nobody can show that more than
# 20,000 people live there, so they are recoded too.
_NOT_COUNTED = (
    "001 002 003 004 005 008 055 090 091 092 093 094 095 096 097 098 099 192 213 269 311 332 340 343 "
    "345 348 353 375 399 419 428 429 459 509 517 518 519 529 533 536 552 555 568 569 578 579 589 621 "
    "632 642 643 649 659 663 682 694 695 696 697 698 699 702 709 715 732 733 742 771 817 818 819 839 "
    "842 848 849 854 858 861 862 866 867 868 869 872 876 885 886 887 888 889 892 896 899 901 909 929 "
    "938 942 962 963 964 965 966 969 987 "
)
RESTRICTED_ZIP3 = frozenset(f"{_FEW_PEOPLE} {_NOT_COUNTED}".split())


# Payers whose brand reads as a person's name to the models ("Oscar", "Molina", "Kaiser
# Permanente"). In an operational CSV column (payer, insurer, carrier) a model name hit that is
# exactly one of these is the payer, not a person (D-31). Elsewhere these are names like any other.
PAYER_NAMES = frozenset(name.casefold() for name in (
    "Aetna", "Anthem", "Cigna", "Humana", "Kaiser", "Kaiser Permanente", "Molina", "Oscar", "Centene",
    "Ambetter", "WellCare", "Tricare", "Medicare", "Medicaid", "Medi-Cal", "UnitedHealthcare",
    "United Healthcare", "Highmark", "Wellmark", "Premera", "Regence", "Optum", "Magellan", "Caremore",
    "Delta Dental", "Blue Cross", "Blue Shield", "Blue Cross Blue Shield", "BCBS", "MetLife", "EyeMed", "VSP", "Medi-Cal",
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
    # medicines by brand or generic name: models take them for people, places or user names (QA-017)
    "Humira", "Enbrel", "Remicade", "Simponi", "Cimzia", "Orencia", "Actemra", "Kevzara", "Rituxan", "Xeljanz",
    "Olumiant", "Rinvoq", "Otezla", "Cosentyx", "Taltz", "Stelara", "Tremfya", "Skyrizi", "Benlysta", "Saphnelo",
    "Plaquenil", "Arava", "Imuran", "CellCept", "Prolia", "Forteo", "Evenity", "Fosamax", "Boniva", "Reclast",
    "Krystexxa", "Uloric", "Zyloprim", "Colcrys", "Mitigare", "Celebrex", "Mobic", "Aleve", "Advil", "Motrin",
    "Tylenol", "Voltaren", "Naprosyn", "Medrol", "Deltasone", "Kenalog", "Depo-Medrol", "Trexall", "Otrexup",
    "Rasuvo", "Azulfidine", "Allegra", "Claritin", "Zyrtec", "Benadryl", "Flonase", "Singulair", "Lasix",
    "Bumex", "Aldactone", "Diovan", "Cozaar", "Norvasc", "Lopressor", "Toprol", "Coreg", "Zestril", "Lipitor",
    "Crestor", "Zocor", "Plavix", "Eliquis", "Xarelto", "Coumadin", "Pradaxa", "Lovenox", "Glucophage",
    "Januvia", "Jardiance", "Farxiga", "Ozempic", "Wegovy", "Mounjaro", "Trulicity", "Victoza", "Lantus",
    "Humalog", "Novolog", "Synthroid", "Levoxyl", "Valium", "Xanax", "Ativan", "Klonopin", "Ambien", "Lunesta",
    "Zoloft", "Prozac", "Lexapro", "Celexa", "Paxil", "Cymbalta", "Effexor", "Wellbutrin", "Remeron", "Elavil",
    "Lyrica", "Neurontin", "Topamax", "Keppra", "Lamictal", "Depakote", "Abilify", "Seroquel", "Zyprexa",
    "Risperdal", "Adderall", "Ritalin", "Concerta", "Vyvanse", "Percocet", "Vicodin", "Norco", "OxyContin",
    "Dilaudid", "Ultram", "Suboxone", "Narcan", "Nexium", "Prilosec", "Protonix", "Pepcid", "Zofran", "Reglan",
    "Miralax", "Colace", "Imodium", "Augmentin", "Keflex", "Zithromax", "Levaquin", "Cipro", "Bactrim",
    "Macrobid", "Flagyl", "Diflucan", "Valtrex", "Tamiflu", "Paxlovid", "Advair", "Symbicort", "Spiriva",
    "Ventolin", "ProAir", "Flovent", "Viagra", "Cialis", "Flomax", "Proscar", "Premarin", "Keytruda", "Opdivo",
    "Herceptin", "Avastin", "Gleevec", "Revlimid", "Ibrance", "Tagrisso", "Xtandi", "Zytiga", "Botox",
    "Dupixent", "Xolair", "Entyvio", "Ocrevus", "Tysabri", "Copaxone", "Aimovig", "Emgality", "Imitrex",
})

# Endings of generic medicine names (WHO stems): "palovarotene", "adalimumab", "tofacitinib".
_DRUG_STEM = re.compile(r"(?i)^(?:[a-z]{4,}(?:mab|nib|tinib|ciclib|parib|zomib|lisib|rafenib|navir|buvir|asvir|"
                        r"previr|tegravir|ciclovir|pril|sartan|olol|dipine|statin|fibrate|gliptin|gliflozin|glutide|"
                        r"glitazone|formin|prazole|tidine|setron|triptan|gepant|zepam|zolam|barbital|oxetine|"
                        r"ipramine|triptyline|azine|peridone|apine|idone|caine|profen|fenac|coxib|oxicam|dronate|"
                        r"rotene|tretinoin|thiazide|semide|terol|tropium|lukast|cillin|mycin|micin|oxacin|cycline|"
                        r"azole|conazole|bendazole|parin|xaban|gatran|grel|cept|kinra|limus|sporin|trexate|"
                        r"uracil|platin|rubicin|taxel|mustine|zolid|penem|bactam|floxacin|sone|solone|onide)"
                        r"|[a-z]{2,}(?:clovir|desivir|[bc]avir|tegravir|amivir|fovir|trelvir|mavir|movir|xavir|piravir))$")      # not every "-vir": "Paramvir" is a name


def drug_like(value: str) -> bool:
    """A single word that is built like a generic medicine name."""
    return bool(_DRUG_STEM.fullmatch(value.strip()))

US_STATES = frozenset("""alabama alaska arizona arkansas california colorado connecticut delaware florida georgia
hawaii idaho illinois indiana iowa kansas kentucky louisiana maine maryland massachusetts michigan minnesota
mississippi missouri montana nebraska nevada ohio oklahoma oregon pennsylvania tennessee texas utah vermont
virginia washington wisconsin wyoming""".split() + [
    "new hampshire", "new jersey", "new mexico", "new york", "north carolina", "north dakota", "rhode island",
    "south carolina", "south dakota", "west virginia", "district of columbia", "puerto rico", "guam",
    "american samoa", "u.s. virgin islands", "virgin islands", "northern mariana islands",
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "dc", "fl", "ga", "hi", "id", "il", "in", "ia", "ks", "ky", "la",
    "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or",
    "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "as", "gu", "mp", "pr", "vi"])
COUNTRY_CODES = frozenset({"us", "usa", "u.s", "u.s.a", "uk", "u.k", "eu", "uae"})
# Countries by their usual English names. A country is larger than a state, so Safe Harbor keeps it
# (45 CFR 164.514(b)(2)(i)(B)): a place a detector calls a state, a city or a location and that is
# one of these is a country, and stays as written.
COUNTRIES = frozenset("""
korea afghanistan albania algeria andorra angola argentina armenia australia austria azerbaijan bahamas bahrain
bangladesh barbados belarus belgium belize benin bhutan bolivia bosnia botswana brazil brunei bulgaria burundi
cambodia cameroon canada chile china colombia comoros congo croatia cuba cyprus czechia denmark djibouti
dominica ecuador egypt eritrea estonia eswatini ethiopia fiji finland france gabon gambia germany ghana greece
grenada guatemala guinea guyana haiti honduras hungary iceland india indonesia iran iraq ireland israel italy
jamaica japan kazakhstan kenya kiribati kosovo kuwait kyrgyzstan laos latvia lebanon lesotho liberia libya
liechtenstein lithuania luxembourg madagascar malawi malaysia maldives mali malta mauritania mauritius mexico
micronesia moldova monaco mongolia montenegro morocco mozambique myanmar namibia nauru nepal netherlands
nicaragua niger nigeria norway oman pakistan palau palestine panama paraguay peru philippines poland portugal
qatar romania russia rwanda samoa senegal serbia seychelles singapore slovakia slovenia somalia spain sudan
suriname sweden switzerland syria taiwan tajikistan tanzania thailand togo tonga tunisia turkey turkmenistan
tuvalu uganda ukraine uruguay uzbekistan vanuatu venezuela vietnam yemen zambia zimbabwe
""".split()) | frozenset({
    "antigua and barbuda", "bosnia and herzegovina", "burkina faso", "cabo verde", "cape verde",
    "central african republic", "costa rica", "cote d'ivoire", "ivory coast", "czech republic",
    "democratic republic of the congo", "dominican republic", "east timor", "timor-leste", "el salvador",
    "equatorial guinea", "great britain", "england", "scotland", "wales", "northern ireland", "guinea-bissau",
    "hong kong", "marshall islands", "new zealand", "north korea", "north macedonia", "papua new guinea",
    "puerto rico", "saint lucia", "san marino", "sao tome and principe", "saudi arabia", "sierra leone",
    "solomon islands", "south africa", "south korea", "south sudan", "sri lanka", "the bahamas", "the gambia",
    "the netherlands", "the philippines", "trinidad and tobago", "united arab emirates", "united kingdom",
    "united states", "united states of america", "vatican city",
})
