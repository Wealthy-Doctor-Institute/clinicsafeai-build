"""Detection on the kinds of chart the first sets lack (2026-12-22, R4.4, R4.5; deid/synth_dev.py): operative,
pathology and radiology reports, handoffs, dictation, capitals, e-mail, tables pasted as text, Canadian forms.
Each test is one cause found by measuring, not one example of it. Rules only, with a model's findings injected
where a case depends on one. Synthetic data only."""
import time

import pytest
from presidio_analyzer import AnalysisExplanation, RecognizerResult

from contracts.tables import field_category, name_shaped
from deid.chart_patterns import chart_hits
from deid.eponyms import eponym_ranges
from deid.pipeline import DeidConfig, Deidentifier
from deid.precision import clinical_ranges, trim_name
from deid.recognizers import context_name_hits, field_hits, table_hits
from deid.refine import is_held, labelled_type, refine
from deid.synth_dev import DevCorpus, word_name_cases
from deid.synth_dev2 import SecondCorpus
from deid.taxonomy import CLINICAL_TERMS


@pytest.fixture(scope="module")
def deid():
    return Deidentifier(DeidConfig(engines=("rules",), allow_list=tuple(CLINICAL_TERMS)))


def replaced(deid, text: str) -> list[tuple[str, str]]:
    spans, _ = deid.detect_with_review(text)
    return [(text[s.start:s.end], s.entity) for s in spans]


def model(text: str, value: str, kind: str, rules: bool = False) -> list[tuple[str, str]]:
    """What is left of one raw finding of a model; what is only asked about has a question mark."""
    start = text.index(value)
    engine = "rules" if rules else "gliner2"
    found = RecognizerResult(kind, start, start + len(value), 0.8, AnalysisExplanation(engine, 0.8), {"engine": engine})
    return [(text[r.start:r.end], r.entity_type + "?" * is_held(r)) for r in refine(text, [found], clinical_ranges(text))]


# -- identifiers that stayed visible ------------------------------------------------------------------------------
@pytest.mark.parametrize("text, value, kind", [
    # dates in the forms charts use; a month and a day after the name of a test is a date, not its value
    ("Arrival: 28Oct2026 22:47", "28Oct2026", "DATE"), ("s/p CABG 3/2019", "3/2019", "DATE"), ("seen 03.14.26", "03.14.26", "DATE"),
    ("collected 2026-03-14T08:30:00Z", "2026-03-14", "DATE"), ("back on the 15th.", "15th", "DATE"), ("MARCH 10 visit", "MARCH 10", "DATE"),
    ("dictated march fourteenth twenty twenty six", "march fourteenth twenty twenty six", "DATE"), ("Next PT 3/14.", "3/14", "DATE"),
    ("INR 3/14 was 2.3", "3/14", "DATE"), ("Seen 4/5 in clinic.", "4/5", "DATE"), ("counseled on 4/25; pharmacist", "4/25", "DATE"),
    # ages over 89 without "year-old"
    ("Turns 103 in May.", "103", "AGE"), ("97F with a fall", "97", "AGE"), ("Mother died of cancer at 93.", "93", "AGE"),
    ("celebrated her 94th birthday", "94", "AGE"), ("She is 92 and lives alone.", "92", "AGE"),
    # people in a list, with a role or a credential, and surnames that are small words
    ("3. Farah, H. - 91yo M DNR", "Farah, H.", "PATIENT"), ("Rm 308A Deshpande 67F s/p TKA", "Deshpande", "PATIENT"),
    ("Report given to Fernanda G., RN", "Fernanda G.", "DOCTOR"), ("Verified by RN Hosseini", "Hosseini", "DOCTOR"),
    ("seen by doctor Kealoha today", "Kealoha", "DOCTOR"), ("PER DR. SHIN WILL RECHECK", "SHIN", "DOCTOR"),
    ("hi dr pettway, thanks", "pettway", "DOCTOR"), ("Seen by Dr. Do today", "Do", "DOCTOR"), ("MD Do notified 0322", "Do", "DOCTOR"),
    ("Emre Yılmaz, MBBS", "Emre Yılmaz", "DOCTOR"), ("Nguyễn Thị Hạnh, RN", "Nguyễn Thị Hạnh", "DOCTOR"),
    ("Infant: Baby Boy Adebayo", "Adebayo", "PATIENT"), ("labeled \"Oyelaran, Ngozi\" and", "Oyelaran, Ngozi", "PATIENT"),
    ("Minh, his son, called", "Minh", "PERSON"), ("his mother (Ramona) called", "Ramona", "PERSON"),
    ("this is bogdan hollingsworth calling about", "bogdan hollingsworth", "PATIENT"),
    # numbers by their label
    ("Reference: A-9398314", "A-9398314", "ID"), ("Case No. 20-CR-24182", "20-CR-24182", "ID"), ("SIN: 615 500 110", "615 500 110", "SSN"),
    ("OHIP #: 1234-567-890-AB", "1234-567-890-AB", "HEALTH_PLAN"), ("RAMQ HOEA 9749 7547", "HOEA 9749 7547", "HEALTH_PLAN"),
    ("Medicare 1EG4-TE5-MK73", "1EG4-TE5-MK73", "HEALTH_PLAN"), ("CLIA 92D7676554", "92D7676554", "LICENSE"),
    ("SSN on file ending 1976", "1976", "SSN"), ("Toronto ON M5V 2T6", "M5V 2T6", "LOCATION"), ("pager 555-0143", "555-0143", "PHONE"),
    # places
    ("418 SE 14th Street, Apt 4B", "418 SE 14th Street, Apt 4B", "STREET"), ("lives at 12 County Road 9", "12 County Road 9", "STREET"),
    ("pharmacy is on tamarack boulevard", "tamarack boulevard", "STREET"), ("Family drove from Coeur d'Alene.", "Coeur d'Alene", "CITY"),
    ("Lives in Truth or Consequences.", "Truth or Consequences", "CITY"),
    ("Performed at Our Lady of Sorrows Hospital", "Our Lady of Sorrows Hospital", "HOSPITAL"),
    ("unable to work at the Port of Duluth since", "Port of Duluth", "ORGANIZATION"),
])
def test_r4_4_identifiers_in_the_forms_charts_use(deid, text, value, kind):
    assert any(value in found and k == kind for found, k in replaced(deid, text)), replaced(deid, text)


@pytest.mark.parametrize("text, value, kind", [
    # first names alone, where the words around them say that a person is meant
    ("with questions call Ingrid our nurse at 846-358-6136", "Ingrid", "PERSON"), ("please contact Astrid at my office", "Astrid", "PERSON"),
    ("can u ask Joaquín from case mgmt to call", "Joaquín", "PERSON"), ("Plan: CBT w/ Desta, RTC 2 wks.", "Desta", "PERSON"),
    ("RTC 12/14 w/ me or Kirstie.", "Kirstie", "PERSON"), ("The left. Sinéad, my husband, drove me", "Sinéad", "PERSON"),
    ("your maternal aunts Kevin and Joaquín had", "Joaquín", "PERSON"), ("Infant named Omar at discharge.", "Omar", "PERSON"),
    ("Father of baby LaShawn Gaines present.", "LaShawn Gaines", "PERSON"), ("Adjuster: Tyrell Gaines +1 (664) 392-7966", "Tyrell Gaines", "PERSON"),
    ("Yoshiko from CVS #4821 in Lake Placid called re", "Yoshiko", "PERSON"),
    ("her son Oscar called", "Oscar", "PERSON"), ("please contact Molina at my office", "Molina", "PERSON"),
    ("FROM: Jun Siddiqui, Referral Coordinator", "Jun Siddiqui", "PERSON"),
    # a name on the line above an address, and before a record number
    ("Statement\nLatoya Choudhury\n6180 S. Cottonwood St\nBangor, ME 04401", "Latoya Choudhury", "PATIENT"),
    ("STANISLAWSKI KHANH   MRN 2448242   51M", "STANISLAWSKI KHANH", "PATIENT"),
    # places and facilities
    ("6180 S. Cottonwood St Fond du Lac MS 30999", "Fond du Lac", "CITY"), ("Walla Walla , OH 95797", "Walla Walla", "CITY"),
    ("Walgreens on E. 3rd St. in Walla Walla, Rx # 5118636", "Walla Walla", "CITY"), ("10353 E. 3rd St., Unit 8", "10353 E. 3rd St., Unit 8", "STREET"),
    ("Transported to MGH. Report to RN", "MGH", "HOSPITAL"), ("Tx eval at UAB pending", "UAB", "HOSPITAL"),
    ("verified, Beaufort County Health Department", "Beaufort County Health Department", "ORGANIZATION"),
    # people in consents, calls, fax headers and orders
    ("I, Marisela Quiñones-Prado, authorize Dr. Lee", "Marisela Quiñones-Prado", "PATIENT"), ("Prescriber Solheim, B., NPI", "Solheim, B.", "DOCTOR"),
    ("Caller Lorraine Petty, dtr", "Lorraine Petty", "PERSON"), ("Chaplain Fr. Tomasz notified", "Tomasz", "PERSON"),
    ("Subject: FW: Theo R. - denial", "Theo R", "PATIENT"), ("See SLP (Hanneke) weekly", "Hanneke", "DOCTOR"),
    ("this 44 yo RH man, Ikaika Kealoha-Brandt, for first seizure", "Ikaika Kealoha-Brandt", "PATIENT"),
    ("Oisín Mac Giolla Bhríde, 4 y.o. here", "Oisín Mac Giolla Bhríde", "PATIENT"), ("ROOM 14. RN T. MACIEJEWSKI", "T. MACIEJEWSKI", "DOCTOR"),
    # facilities by a label, by what stands around them, and in capitals
    ("LIVES AT BRIAR GLEN ASSISTED LIVING. PCP", "BRIAR GLEN ASSISTED LIVING", "ORGANIZATION"), ("Funeral home: Milner & Orr. TOD", "Milner & Orr", "ORGANIZATION"),
    ("Home health (Angels at Home) M/W/F", "Angels at Home", "ORGANIZATION"), ("Preschool at Little Acorns.", "Little Acorns", "ORGANIZATION"),
    ("NICU summary from St. Agnes? Fax", "St. Agnes", "HOSPITAL"), ("Performed at Cascadia Reference Lab, by", "Cascadia Reference Lab", "ORGANIZATION"),
    ("Prairie Rose Drug | 119 W 2nd St | F 701 555 0113", "Prairie Rose Drug", "ORGANIZATION"), ("referees for the Tri-Valley Soccer League. See", "Tri-Valley Soccer League", "ORGANIZATION"),
    ("4400 Industrial Pkwy, Yakima WA. Dir", "Yakima", "CITY"), ("HEP via MedBridge code 7HXQ9KPL.", "7HXQ9KPL", "ID"),
    ("discharged from Harborview Heights on Jul. 18", "Harborview Heights", "HOSPITAL"), ("presents after a fall at Home Depot. Per", "Home Depot", "ORGANIZATION"),
    ("I slipped at work, at Dollar General, on 3/31/25", "Dollar General", "ORGANIZATION"), ("He lives at Heritage Oaks in Kenai", "Heritage Oaks", "ORGANIZATION"),
    ("Rheumatology, Hôpital Sainte-Justine", "Hôpital Sainte-Justine", "HOSPITAL"), ("TO: VA Black Hills   FAX: 605-555-0111", "VA Black Hills", "ORGANIZATION"),
    ("Lakeshore Regional\n17106 Route 66 #108\nOzark, MI 63512", "Lakeshore Regional", "HOSPITAL"),
    # a town after a care home, a store or a clinician
    ("The Birches Memory Care, Walla Walla. Dx", "Walla Walla", "CITY"), ("Farhad from CVS #4821 in Kapaa called re", "Kapaa", "CITY"),
    ("Referred by optometrist Solveig Abernathy, OD, Bangor. RTC 6 wks.", "Bangor", "CITY"), ("Walgreens on Avenue B in Walla Walla, Rx", "Avenue B", "STREET"),
    ("Provider address: 9632 Heron Pt Waxahachie TX 69521", "9632 Heron Pt", "STREET"),
    # names with an initial, a point or a misread letter in them, or broken over a line
    ("given by É. Banerjee today", "É. Banerjee", "DOCTOR"), ("cardiologist is Jun C Zielinski, DO.", "Jun C Zielinski", "DOCTOR"), ("HCPOA Danielle St.Clair (584", "Danielle St.Clair", "PERSON"),
    ("St.Clair is a 66M w/ cirrhosis", "St.Clair", "PATIENT"), ("RE : S1mran Grcwal   DOB", "S1mran Grcwal", "PATIENT"), ("As you know , Simran\nGrewal has a history", "Simran\nGrewal", "PATIENT"),
    ("morning! Hollingsworth in 12 is asking when", "Hollingsworth", "PATIENT"), ("(2) Employee name (First Middle Last): Shabnam B. Do\n(3)", "Shabnam B. Do", "PATIENT"),
    # numbers written in groups, and a trial log
    ("BIN 610014, PCN MEDDPRIME, ID 620388638).", "620388638", "HEALTH_PLAN"),
    ("SSN: 123 45 6789", "123 45 6789", "SSN"), ("DL# D123-4567-8901", "D123-4567-8901", "LICENSE"),
    ("Subj ID\tInitials\tScreen date\n156-001\tDI\t2025-03-09\n118-002\tSV\t2025-07-04", "118-002", "ID"),
    ("Parent/guardian (print): Dwayne Le   Cell: (757)868-2403", "Dwayne Le", "PERSON"),
    # dates
    ("PAIN BEGAN MAY 23.", "MAY 23", "DATE"), ("Cr 3.1 (Aug) -> 3.4 today", "Aug", "DATE"),
    ("Subject\tInitials\tScreen date\n156-001\tDI\t2025-03-09\n118-002\tSV\t2025-07-04", "118-002", "ID"),
])
def test_r4_4_what_the_models_miss_now_and_then_has_a_rule(deid, text, value, kind):
    assert any(value in found and k == kind for found, k in replaced(deid, text)), replaced(deid, text)


def test_r4_4_a_road_and_its_town_are_two(deid):
    assert {("2058 Tamarack Blvd", "STREET"), ("Las Cruces", "CITY")} <= set(replaced(deid, "address: 2058 Tamarack Blvd Las Cruces ME 62286"))
    assert ("The Birches Memory Care", "ORGANIZATION") in replaced(deid, "fell last night at The Birches Memory Care, hit head")
    assert ("Bangor", "CITY") in replaced(deid, "From Bangor, ME. Uses a cane")
    assert ("From Mobile", "CITY") in replaced(deid, "From Mobile, AL. Uses a mobile app")      # alone, "Mobile" reads as a label
    assert ("St. Johnsbury", "CITY") in replaced(deid, "13619 E. 3rd St., Unit 13, St. Johnsbury, MI 36025")
    assert ("St. Luke's-Roosevelt", "HOSPITAL") in replaced(deid, "26 Apr 2025 @ 3:45PM, St. Luke's-Roosevelt, 2422 Highway 12.")
    assert ("Harborview Heights", "HOSPITAL") in replaced(deid, "Harborview Heights\n16711 N Halsted St\nBangor, ME 04401")


@pytest.mark.parametrize("text", [
    "call Radiology at ext 5", "please contact Aetna at once", "ask Pharmacy to verify", "Discussed w/ Cardiology, agrees", "PT w/ TheraBand, HEP given",
    "Transferred to PACU stable", "transferred to ICU overnight", "admitted to MICU", "Sent to CT for imaging", "Take 1 tablet in (AM)", "MAY REPEAT IN 5 MIN",
    "She may 2 days later resume", "Seen at UC today", "brought to OR", "d/c to SNF", "stent placed to LAD", "Device named Fitbit", "referred to ENT",
    "Subject: Test results\nBody follows", "Cc: Billing Dept\nDate", "PT (Monday) and OT", "Home health (PT and OT) ordered", "Breast CA. Colon CA.", "ICD code M17110",
    "hospice (Comfort care)", "Discharged to Home. Discharged from Observation", "labs sent to Pathology", "He lives at Home", "TO: Whom It May Concern", "To: All Staff",
    "bed in 12 is ready", "Patient in 12 is asking", "Discharge in 2 is planned", "3 Tylenol Pt states", "Vitamin D. Hepatitis C. Factor V.", "Subject: Vitamin D. - level", "ASSISTED LIVING FACILITY", "NURSING HOME PLACEMENT", "pharmacy: Same as above",
    "SLP (Dysphagia) consult", "I, too, agree", "Take with Eliquis.", "session w/ Humira.", "Discharged to LTAC", "call Poison Control at", "contact Medtronic at", "transferred to TCU",
])
def test_r4_5_and_the_same_words_without_a_name_stay(deid, text):
    assert replaced(deid, text) == []


@pytest.mark.parametrize("text, found, kind, left", [
    # what stands around a value and says nothing about anybody stays: a relative, a credential, a time of day
    ("After-care contact: grandma Kevin", "grandma Kevin", "PERSON", [("Kevin", "PERSON")]), ("her aunt Rosa called", "aunt Rosa", "PERSON", [("Rosa", "PERSON")]),
    ("MD Xiong notified", "MD Xiong", "DOCTOR", [("Xiong", "DOCTOR")]), ("cardiologist is Paloma Wongsakul MD. Next", "Paloma Wongsakul MD.", "DOCTOR", [("Paloma Wongsakul", "DOCTOR")]),
    ("ATTENDING: Rebecca Stahl, M.D.", "Rebecca Stahl, M.", "DOCTOR", [("Rebecca Stahl", "DOCTOR")]), ("Sonographer: Ama Iwu RDCS", "Ama Iwu RDCS", "HOSPITAL", [("Ama Iwu", "DOCTOR")]),
    ("PHONE MESSAGE 5/7  1440", "5/7  1440", "DATE", [("5/7", "DATE")]), ("on 10.29.2025 08:05 by", "10.29.2025 08:05", "DATE", [("10.29.2025", "DATE")]),
    ("Exam date: 09.01.2025 08:41", "09.01.2025 08", "DATE", [("09.01.2025", "DATE")]), ("Oct 10 2024", "Oct 10 2024", "DATE", [("Oct 10 2024", "DATE")]),
    ("seen May 16 2025 11:53 AM", "May 16 2025 11:53 AM", "DATE", [("May 16 2025", "DATE")]), ("on 12 October", "12 October", "DATE", [("12 October", "DATE")]),
    ("TO: MGH Medical Records", "MGH Medical Records", "ORGANIZATION", [("MGH", "ORGANIZATION")]),
    # and what is no identifier at all
    ("needs PA (BIN 610014, PCN X)", "BIN 610014", "HEALTH_PLAN", []), ('labeled "left forearm" is a shave. Tan', "left forearm", "PATIENT", []),
    ("GAD-7 14, Columbia low risk.", "Columbia", "LOCATION", []), ("Dr. Quach in oculoplastics on", "oculoplastics", "HOSPITAL", []),
    ("GAD-7 14, Columbia low risk.", "Columbia", "STATE", []), ("Exam date: 09.01.2025 08:41", "09.01.2025 08", "PHONE", [("09.01.2025", "DATE")]),
    ("mrn7731904 seen", "mrn7731904", "MRN", [("7731904", "MRN")]), ("Tel:217-555-0111Fax:217-555-0112", "217-555-0111Fax", "PHONE", [("217-555-0111", "PHONE")]),
    ("PatientName:MariaGonzalezDOB:01/02/1950", "MariaGonzalezDOB", "PATIENT", [("MariaGonzalez", "PATIENT")]),
    # two things in one finding, or one of another kind
    ("referred by Dr. Subramaniam of Blue Mesa Family Practice. Risks", "Subramaniam of Blue Mesa Family Practice", "DOCTOR", [("Blue Mesa Family Practice", "HOSPITAL"), ("Subramaniam", "DOCTOR")]),
    ("referred by Dr. Subramaniam of Blue Mesa Family Practice. Risks", "Subramaniam of Blue Mesa Family Practice", "HOSPITAL", [("Subramaniam", "DOCTOR"), ("Blue Mesa Family Practice", "HOSPITAL")]),
    ("widowed, retired from United Parcel Service, born", "United Parcel Service", "PATIENT", [("United Parcel Service", "ORGANIZATION")]),
    ("films from Shriners Children's Eastmoor", "Shriners Children's Eastmoor", "PATIENT", [("Shriners Children's Eastmoor", "HOSPITAL")]),
    # the type a number has by the words before it
    ("insurance aetna id W2281 90417.", "W2281 90417", "ID", [("W2281 90417", "HEALTH_PLAN")]), ("PCN MEDDPRIME, ID 673172438)", "673172438", "ID", [("673172438", "HEALTH_PLAN")]),
])
def test_r4_5_edges_that_are_no_part_of_the_value(text, found, kind, left):
    assert model(text, found, kind) == left


@pytest.mark.parametrize("text, value", [
    # dates in unusual writing
    ("visit 3-14, stable", "3-14"), ("the week of the 9th he", "the 9th"), ("on 14.III.2026", "14.III.2026"), ("in March of 2026", "March of 2026"), ("seen 3 /14/ 2026", "3 /14/ 2026"),
    ("on 8. 9. 2026 again", "8. 9. 2026"), ("August 9 , 2026", "August 9 , 2026"), ("imaging 2026-03 showed", "2026-03"), ("dose 3/14@0900 given", "3/14"), ("Jan2026 labs", "Jan2026"), ("11-3 f/u scheduled", "11-3"),
    ("widow, b. 1931, lives", "1931"),
    ("cut herself last Thanksgiving", "Thanksgiving"), ("fell on New Year's Eve", "New Year's Eve"), ("battery ERI est Q2 2027", "Q2 2027"), ("since summer 2025", "summer 2025"),
    # numbers nothing labels, and labels the first rules lack
    ("7731904 Delgado", "7731904"), ("Delgado (7731904)", "7731904"), ("scan MR-88213 done", "MR-88213"), ("see #44821 please", "#44821"), ("specimen S26-01177", "S26-01177"), ("2026-04471 filed", "2026-04471"),
    ("note WC-2026-00417", "WC-2026-00417"), ("policy XJ 4471 882", "XJ 4471 882"), ("badge 44712", "44712"), ("LKT 4471 plate", "LKT 4471"), ("car 1HGCM82633A004352", "1HGCM82633A004352"),
    ("sent 1Z999AA10123456784", "1Z999AA10123456784"), ("conf QX7P2L", "QX7P2L"), ("grp 00447-1", "00447-1"),
    ("DOB O7/11/1952 per scan", "O7/11/1952"), ("presented on l4/02/2026 with", "l4/02/2026"), ("exam Nov the 5th", "Nov the 5th"), ("move the 14th appt", "the 14th"), ("adm 09-12 | d/c 09-15", "09-12"),
    ("Malvern VIC 3144", "3144"), ("Leeds LS1 4AP, UK", "LS1 4AP"), ("Provider No 248871KW", "248871KW"), ("Case No. 24 L 003318", "24 L 003318"), ("his car (plate HRX 2280)", "HRX 2280"),
    ("cell is four oh six, five five five, oh one eight two", "four oh six, five five five, oh one eight two"),
    # people where only the shape of the text says so
    ("Recipient\tDonor\tRel\nBui, Thanh\tBui, Linh\tsib\nAchieng, Beatrice\tOtieno, Felix\tspouse", "Otieno, Felix"), ("JEROME WATERS v. MIDLAND CARTAGE CO., Case", "JEROME WATERS"),
    ("Rain (they/them; 22) is a junior", "Rain"), ("Bed 6 Marchetti-Lowe ankle fx", "Marchetti-Lowe"), ("Bed 3 Haddix CP trop neg", "Haddix"), ("ortho Bhalla coming", "Bhalla"), ("seen with Attg Lindqvist", "Lindqvist"),
    ("its Walt Iverson's daughter", "Walt Iverson"), ('for Priyanka "Pri" Venkat, 16', 'Priyanka "Pri" Venkat'), ("SOREN K DAHL\nID: XQP882140077", "SOREN K DAHL"), ("two dads, Mark and Luis.", "Luis"),
    ("signed t. reyes rn", "t. reyes"), ("kim from lab says redraw", "kim"), ("Thank you for referring Alasdair, who", "Alasdair"), ("Mr. Leilua was 97.", "97"),
    # small places
    ("COURT OF COOK COUNTY", "COOK COUNTY"), ("to 200 W. Adams, Ste 2100", "200 W. Adams"), ("PCP: NORTHFIELD CLINIC  507-555-0104", "NORTHFIELD CLINIC"), ("a junior at Oberlin.", "Oberlin"), ("Lincoln HS team", "Lincoln"),
    ("lives in the Bronx", "Bronx"), ("a farm outside Minot", "Minot"), ("drove 2 hours from Bend", "Bend"), ("home in Truckee", "Truckee"), ("an Elko native", "Elko"), ("a Barstow resident", "Barstow"),
    ("the Navajo Nation", "Navajo Nation"), ("Pine Township road", "Pine Township"), ("Ely MN 55731", "Ely"), ("at 5th and Main", "5th and Main"), ("lives 1440 Main, Ely", "1440 Main"), ("the 45402 area", "45402"),
    ("by plane from Nome yesterday", "Nome"), ("stays with aunt in Yuma", "Yuma"),
])
def test_r4_4_what_no_model_reports_is_found_or_asked_about(deid, text, value):
    spans, review = deid.detect_with_review(text)
    at, seen = text.index(value), [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    assert all(any(a <= i < b for a, b in seen) for i in range(at, at + len(value)) if text[i].isalnum()), seen


@pytest.mark.parametrize("text", [
    "WBC 1000-1500 range", "PMID 12345678 cited", "return in 10-12 weeks", "seen 3-4 times", "COVID-19 and IL-6", "HLA-B27 positive", "switched from Humira to Enbrel", "flare in Crohn's", "0.12345678 g",
    "bp 178/92 today", "LACE 11 and DRG 291", "Christmas tree cataract", "falls in spring and fall", "0640 up to void\n0715 back to bed",
    "Bed 12 Ready for transfer", "Bed 3 Clean", "Bed 5 EtOH", "Room 4 Hold", "seen at VA 2210", "Ortho following", "its fine", "the 5th toe", "one two three step", "blood from lab says hemolyzed",
    "viral load 1200000 copies", "BP 120-130 over 70-80", "ran 3-5 miles", "NCT04512345 trial", "in Radiology and in PACU", "from Friday to Monday", "J1885 x 2", "lot 88213A given", "SpO2 88-92%", "L4-5 fusion",
])
def test_r4_5_what_only_looks_like_a_number_or_a_place_stays(deid, text):
    spans, review = deid.detect_with_review(text)
    assert not spans and not review, ([text[s.start:s.end] for s in spans], [text[r["start"]:r["end"]] for r in review])


def test_r4_5_a_post_after_a_clinician_is_no_town(deid):
    for post in ("Chief Resident", "Cardiology", "Medical Director", "Professor"):
        assert all(kind != "CITY" for _, kind in replaced(deid, f"Seen by Rosa Lee, MD, {post}. Plan made"))


def test_r4_4_every_field_of_a_line_is_read():
    text = "Last Name: tran   First Name: tuan   MI: S"
    assert {text[a:b] for a, b, _, _ in field_hits(text)} >= {"tran", "tuan"}


def test_r4_4_people_in_a_table_pasted_with_tabs_or_spaces():
    for sep in ("\t", "    "):
        rows = [["Patient", "DOB", "MRN", "Provider"], ["Linh Dang", "13 August 1953", "512-94-1496", "Pangilinan"], ["Yaw Asante", "2/3/61", "4482913", "Kealoha"]]
        text = "\n".join(sep.join(r) for r in rows)
        found = {(text[a:b], kind) for a, b, kind in table_hits(text)}
        assert {("Pangilinan", "DOCTOR"), ("Kealoha", "DOCTOR"), ("Linh Dang", "PATIENT"), ("512-94-1496", "MRN")} <= found
    text = "Medication\tDose\tPrescriber\nSynthroid\t20 mg\tTremblay"
    assert {(text[a:b], kind) for a, b, kind in table_hits(text)} == {("Tremblay", "DOCTOR")}


def test_r4_4_a_name_broken_over_a_line_end_stays_whole_and_a_list_of_names_does_not_join():
    text = "Thank you for seeing her. As you know, Kealani\nKahananui has gout."
    assert model(text, "Kealani\nKahananui", "PATIENT") == [("Kealani\nKahananui", "PATIENT")]
    text = "Seen today:\nRosa Delgado\nKim Lee"
    assert model(text, "Rosa Delgado\nKim Lee", "PATIENT") == [("Rosa Delgado", "PATIENT"), ("Kim Lee", "PATIENT")]


def test_r4_4_small_words_inside_the_name_of_a_place_do_not_end_it():
    text = "Our Lady of Sorrows Hospital called"
    assert trim_name(text, 0, len(text), place=True) == (0, len("Our Lady of Sorrows Hospital"))
    assert trim_name("Black tarry", 0, 11, place=True) == (0, 5)


# -- what a finding covers and what it is called --------------------------------------------------------------------
@pytest.mark.parametrize("text, value, kind, left", [
    ("Dear Dr . Shin ,", "Dr . Shin", "DOCTOR", [("Shin", "DOCTOR")]),
    ("signed: Michael Vaughn, MD 12/31", "Michael Vaughn, MD", "ORGANIZATION", [("Michael Vaughn", "DOCTOR")]),
    ("HPI: 98-year-old with", "98-year-old", "AGE", [("98", "AGE")]),
    ("callback 553.858.1389\nPt reports", "553.858.1389\nPt", "PHONE", [("553.858.1389", "PHONE")]),
    ("Claim #: 6240411234", "6240411234", "PHONE", [("6240411234", "ID")]),
    ("MRN: 549-52-3841", "549-52-3841", "SSN", [("549-52-3841", "MRN")]),
    ("RN Tehrani, LCSW\nLic. # SW67377", "LCSW\nLic. # SW67377", "HEALTH_PLAN", [("SW67377", "LICENSE")]),
    ("Unit: 4 West\nRm 308A Deshpande 67F s/p", "4 West\nRm 308A Deshpande 67F", "STREET", [("Deshpande", "PERSON")]),
    ("at 2058 Tamarack Blvd Las Cruces ME 62286", "2058 Tamarack Blvd Las Cruces", "STREET", [("Las Cruces", "CITY"), ("2058 Tamarack Blvd", "STREET")]),
    ("Provider: Lee, Davis Rheumatology Associates", "Davis Rheumatology Associates", "DOCTOR", [("Davis Rheumatology Associates", "HOSPITAL")]),
    ("her boss at work; works at Harlan Tool & Die", "Harlan Tool & Die", "HOSPITAL", [("Harlan Tool & Die", "ORGANIZATION")]),
    ("MRN 8452515   30M   ASA 3", "8452515   30M   ASA 3", "MRN", [("8452515", "MRN")]),
])
def test_r4_5_a_finding_keeps_to_the_identifier_and_its_type(text, value, kind, left):
    assert model(text, value, kind) == left


@pytest.mark.parametrize("before, kind", [("Member ID #: ", "HEALTH_PLAN"), ("Claim #: ", "ID"), ("NPI ", "LICENSE"), ("serial no. ", "DEVICE"),
                                          ("Fax: ", "FAX"), ("medical record number ", "MRN"), ("Order: ", "ID"), ("in order ", None),
                                          ("the group ", None), ("weighed ", None)])
def test_r4_5_the_label_right_before_a_number_names_it(before, kind):
    assert labelled_type(before + "482913", len(before)) == kind


# -- clinical text that was replaced or asked about --------------------------------------------------------------------
@pytest.mark.parametrize("text, value, kind", [
    ("fall risk, ASA III. A1c 7.4%, Plt 214", "ASA III. A1c 7.4%", "HEALTH_PLAN"), ("ED ETA 1800. Bed", "1800", "ID"),
    ("MD notified 0322, family", "0322", "ID"), ("Emergency Department note", "Emergency Department", "ORGANIZATION"),
    ("ask Infectious Disease to see", "Infectious Disease", "ORGANIZATION"), ("arrived via EMS today", "EMS", "ORGANIZATION"),
    ("per the American College of Rheumatology guideline", "American College of Rheumatology", "ORGANIZATION"),
    ("Tdap (Boostrix) given", "Boostrix", "ORGANIZATION"), ("Generator: Medtronic Azure", "Medtronic", "ORGANIZATION"),
    ("Oak Lin, MD, FAASM\nHt", "FAASM", "ORGANIZATION"), ("labeled left forearm is a tan shave".capitalize(), "left forearm", "CITY"),
    ("Bed is on 4 West today", "4 West", "STREET"), ("signed out at 0700 pending CT", "0700 pending CT", "STREET"),
    ("RA lead: threshold", "RA", "DOCTOR"), ("Gave Lantus 22 units", "Lantus 22", "HOSPITAL"), ("came from Poland in 1950", "Poland", "CITY"),
    ("Iraq 2005-2006 tour", "2005-2006", "DATE"), ("ANESTHESIA: General endotracheal", "General", "DOCTOR"),
    ("daughter who manages meds. Pharmacy contact", "meds. Pharmacy", "ORGANIZATION"),
])
def test_r4_5_what_cannot_be_an_identifier_is_dropped(text, value, kind):
    assert model(text, value, kind) == []


@pytest.mark.parametrize("text, value, kind", [
    ("Works at Pfizer as a chemist", "Pfizer", "ORGANIZATION"), ("transferred from MGH today", "MGH", "HOSPITAL"),
    ("Employer: Medtronic", "Medtronic", "ORGANIZATION"), ("SEEN BY DR. MA TODAY", "MA", "DOCTOR"), ("lives in springfield", "springfield", "CITY"),
    ("Lebanon, PA", "Lebanon", "CITY"), ("Tri-County General called", "Tri-County General", "HOSPITAL"),
])
def test_r4_5_the_same_words_with_a_person_or_an_employer_around_them_stay_hidden(text, value, kind):
    assert model(text, value, kind) == [(value, kind)]


@pytest.mark.parametrize("text, kept", [
    ("PROCEDURE: Hartmann's procedure through a Pfannenstiel incision.", ["Hartmann's procedure", "Pfannenstiel incision"]),
    ("Neer and Hawkins-Kennedy positive, Speed's neg.", ["Neer and Hawkins-Kennedy positive", "Speed's neg"]),
    ("Kerley B lines per Fleischner criteria; Hickman line in place.", ["Kerley B lines", "Fleischner criteria", "Hickman line"]),
    ("WOLFF-PARKINSON-WHITE; history of Barrett's.", ["WOLFF-PARKINSON-WHITE", "Barrett's"]), ("Foley removed.", ["Foley removed"]),
])
def test_r4_5_instruments_operations_and_signs_named_after_people(text, kept):
    joined = " | ".join(text[a:b] for a, b in eponym_ranges(text))
    assert all(k in joined for k in kept), joined


@pytest.mark.parametrize("text, person", [("Kelly foot pain", "Kelly"), ("Kelly's procedure went well", "Kelly"), ("Dr. Hickman line placed", "Hickman"),
                                          ("Rosa Hartmann procedure tomorrow", "Hartmann"), ("Harris test results", "Harris")])
def test_r4_5_a_person_with_such_a_name_is_not_a_thing(text, person):
    at = text.index(person)
    assert not any(a <= at < b for a, b in eponym_ranges(text))


@pytest.mark.parametrize("text, value", [("pT1cN0", "pT1cN0"), ("L4-5 disc bulge", "L4-5"), ("NIHSS 4;", "NIHSS 4"), ("Clark level III", "level III"),
                                         ("closed with 2-0 Vicryl", "2-0"), ("Norco 5/325 PO", "5/325"), ("ABG 7.31/44/82/21", "7.31/44/82/21"),
                                         ("level 3   99213   $ 236.00", "99213"), ("Child-Pugh B.", "Child-Pugh B"), ("O2 2L", "O2")])
def test_r4_5_more_clinical_numbers_are_never_identifiers(text, value):
    at = text.index(value)
    assert any(a <= at and at + len(value) <= b for a, b in clinical_ranges(text)), clinical_ranges(text)


def test_r4_5_a_measured_fraction_is_no_date_and_a_date_after_a_measure_is_one(deid):
    text = "MMT 4/5, Berg 48/56, TOF 4/4, AKI 2/2 ATN. Vision 20/40, weight 3/14: 180. Hours 7-4."
    assert replaced(deid, text) == [("3/14", "DATE")]


@pytest.mark.parametrize("text, date", [
    ("Psych intake 3/14.", "3/14"), ("PAP 3/12 normal", "3/12"), ("Pain clinic 3/10 with Dr. Lee", "3/10"), ("Colonoscopy 5/5, polyps", "5/5"),
    ("Flu shot 4/4", "4/4"), ("next cycle 2026-03", "2026-03"), ("Seen 2/2 at noon", "2/2"), ("Hgb 3/14 9.8", "3/14"), ("Vision test 3/20", "3/20"),
])
def test_r4_4_a_date_beside_a_clinical_word_is_still_a_date(text, date):
    assert model(text, date, "DATE") == [(date, "DATE")]
    at = text.index(date)
    assert not any(a <= at and at + len(date) <= b for a, b in clinical_ranges(text))


@pytest.mark.parametrize("text, date", [
    ("Nottingham grade 2\n- 2022-10-10: lumpectomy", "2022-10-10"), ("stage 3 - 10/12/2024 staging", "10/12/2024"), ("BP 120/80\n- 3/14/2026: seen", "3/14/2026"),
    ("pain 4/10\n- 3/14: seen", "3/14"), ("INR 2.3\n- 3/14 seen", "3/14"), ("ECOG 1 - 2024-05-06", "2024-05-06"),
])
def test_r4_4_a_measurement_ends_where_a_date_starts(deid, text, date):
    assert (date, "DATE") in replaced(deid, text)


def test_r4_5_a_range_is_still_a_measurement():
    for text in ("grade 2-3", "stage 1 - 2", "WBC 4.5 - 11.0", "pain 4/10 - 6/10", "EF 55 - 60%"):
        assert clinical_ranges(text), text


def test_r4_4_a_zip_code_after_a_visit_is_no_billing_code(deid):
    assert ("45402", "ZIP") in replaced(deid, "Home visit, Dayton, OH 45402")


@pytest.mark.parametrize("text, value, kind", [
    ("Seen at lakeview clinic yesterday", "lakeview clinic", "HOSPITAL"), ("Moved here from yreka", "yreka", "CITY"),
    ("Has family in kenai", "kenai", "CITY"), ("Her daughter, maria, called", "maria", "PERSON"), ("Discussed plan. maria agrees", "maria", "PERSON"),
    ("Spoke with jamal today", "jamal", "PERSON"), ("Pt Jones #4482 called", "4482", "MRN"), ("pharmacist Jose Ward.", "Jose Ward", "PERSON"),
    ("seen by Anna Post today", "Anna Post", "DOCTOR"),
])
def test_r4_4_what_must_not_be_dropped_or_cut(text, value, kind):
    assert model(text, value, kind) == [(value, kind)]


def test_d49_a_message_subject_and_a_heading_are_no_person():
    assert field_category("Subject") == (None, False) and field_category("Legal") == (None, False)
    assert not name_shaped("question about my meds") and name_shaped("will walker")
    assert field_category("Circulator") == ("DOCTOR", True) and field_category("Adjuster") == ("PERSON", True)
    assert field_category("Charge") == (None, False)                          # a column of amounts


def test_d49_a_sentence_after_a_label_is_no_name(deid):
    assert replaced(deid, "Doctor: Good morning, how are you?\nDoctor: Which knee?") == []


# -- the sets and the time --------------------------------------------------------------------------------------------
def test_r6_3_the_development_sets_are_the_same_every_time_and_well_marked():
    for corpus in (DevCorpus, SecondCorpus):
        first, again = corpus(3).generate(50), corpus(3).generate(50)
        assert [c.note.text for c in first] == [c.note.text for c in again]
        for c in first:
            assert not any(mark in c.note.text for mark in ("{", "}", "[[", "]]")), c.note.note_id
            assert c.note.gold and all(c.note.text[s:e].strip() for s, e, _ in c.note.gold)
    assert len(word_name_cases()) > 2000


RUNS = {"words": "Aa " * 17000, "capitals": "AA " * 17000, "digits": "1" * 50000, "numbers": "12 " * 17000, "commas": "Aa, " * 12500, "hyphens": "Aa-" * 17000,
        "fractions": "12/" * 17000, "saints": "St. " * 12500, "labels": "a: " * 17000, "wide": "a:  " * 12500, "tabs": "Aa\t" * 17000,
        "eponyms": "Neer and " * 5500, "kin": "son " * 12500, "of": "Aa of " * 8500, "quotes": "Aa's " * 10000, "months": "May 2 " * 8500, "dates": "grade 2 - 3/14/2026 " * 2500,
        "tab run": "\t" * 20000, "tabs and spaces": "\t " * 10000}


@pytest.mark.parametrize("run", RUNS.values(), ids=RUNS.keys())
@pytest.mark.parametrize("rule", [chart_hits, field_hits, table_hits, eponym_ranges, clinical_ranges, context_name_hits], ids=lambda f: f.__name__)
def test_sec10_every_rule_takes_linear_time_on_a_long_line(rule, run):
    t0 = time.perf_counter()
    rule(run)
    assert time.perf_counter() - t0 < 3.5
