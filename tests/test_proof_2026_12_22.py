"""A finding is left as written only when the text proves it harmless (D-59, R4.4, R4.5; deid/proof.py).

The first tests put real names, towns, employers and numbers where clinical words stand in a note and let a
model report them: each must be hidden or asked about, in the first pass and in the second check. The others
list what counts as proof and what does not. Rules only, with a model's findings injected. Synthetic data only."""
import re

import pytest
from presidio_analyzer import AnalysisExplanation, RecognizerResult

import deid.pipeline as pipeline
from deid.eponyms import EVERYDAY_EPONYMS, doubtful_eponyms, eponym_ranges, own_noun
from deid.pipeline import DeidConfig, Deidentifier
from deid.precision import clinical_ranges, doubtful_ranges
from deid.proof import FOUND, HARMLESS, HELD, date_verdict, name_verdict, number_verdict, place_verdict
from deid.taxonomy import CLINICAL_TERMS
from deid.vocabulary import ACRONYMS, BRANDS, GENERIC_WORDS, MEDICINES, NAMESAKES

# A line of a note with one place in it where a clinical word stood.
SLOTS = ["Down syndrome, {}, Raynaud's phenomenon.", "Exam: Babinski downgoing, {} noted.", "Medications include {} and Lasix.", "Infectious disease sees the patient for the {}.",
         "HX CHF, AFIB, {} AND COPD.", "Titrated to {} with a ResMed mask.", "Impression: {}.", "GBS neg, {}, rubella immune.", "Course: WBC 9.4, Cr 1.02. {}. Ortho consulted.",
         "Plan: PT and OT, {}, RTC 2 wks.", "Lachman neg, {}, Berg 47/56.", "Findings: 6 mm polyp, {}. Plan: repeat in 5 y.", "{} 3+ tonsils, uvula midline.", "Endorses anxiety, {}, no SI."]
VALUES = {
    "PATIENT": "Hartmann Kelly Foley Allen Graham Case Page Ward Bishop Hickman Mayo Berg Katz Norton Braden Gleason Graves Addison Huntington Conn Weiss Okafor Do Ma Ng Core Street Armour Abbott Baxter Zimmer".split(),
    "PERSON": ["Grace Hartmann", "Will Case", "Maria Romberg", "Anna Hickman", "Lou Foley", "Thomas Berg", "Wei Sun", "Anna March", "Lee Jun", "Skyla", "Mirena", "Ada", "Tia", "Ana", "Pearl", "Constance", "Autumn"],
    "CITY": "Bethesda Columbia Denver Berlin Richmond Salem Nottingham Huntington Barre Geneva Lebanon Peru Norco Ely Nome Mobile".split() + ["Coeur d'Alene", "Cut Bank"],
    "ORGANIZATION": "Abbott Baxter Medtronic Pfizer Stryker CVS Walgreens Aetna Humana Kaiser Oscar Tyson".split() + ["Home Depot", "Family Dollar", "National Grid", "Lakeside Dental", "American Red Cross"],
    "HOSPITAL": "MGH UAB UCSF BMC Mercy Kaiser Geisinger Tufts".split() + ["Mount Sinai", "Family Health Center", "Community General", "Boston Medical"],
    "MRN": ["7731904", "88213", "4417", "0322", "77-1234", "A4417", "XK 2214", "412"],
    "DEVICE": ["PM749078", "88213", "G1480", "CP-2231", "7731"], "VEHICLE": ["7ABC123", "LKT-4471", "GTX 881"], "ZIP": ["45402", "02139", "84130-0432"],
    "DATE": ["3/49", "3-14", "14/3", "Mar 14", "2026/3/14", "14.3.26", "the 9th", "3/14-3/16"], "STREET": ["412 elm st", "88 Broadway", "55 S 300 E", "Unit 12", "7 rose court"],
    "PHONE": ["555-0143", "x4417", "ext 4417"], "USERNAME": ["jsm1th", "rosa_d"],
}


@pytest.fixture(scope="module")
def deid():
    return Deidentifier(DeidConfig(engines=("rules",), allow_list=tuple(CLINICAL_TERMS)))


@pytest.fixture
def reported(monkeypatch):
    """Lets a model report one span on top of what the rules find."""
    real, spans = pipeline.raw_results, []
    monkeypatch.setattr(pipeline, "raw_results", lambda analyzer, text: list(real(analyzer, text)) + spans)

    def report(kind: str, start: int, end: int, score: float = 0.8) -> None:
        spans[:] = [RecognizerResult(kind, start, end, score, AnalysisExplanation("gliner2", score), {"engine": "gliner2"})]
    return report


def slots(kind):
    for i, value in enumerate(VALUES[kind]):
        for k in range(3):
            before, after = SLOTS[(3 * i + k) % len(SLOTS)].split("{}")
            yield before + value + after, len(before), len(before) + len(value)


@pytest.mark.parametrize("kind", VALUES)
def test_d59_what_a_model_finds_in_a_clinical_place_is_hidden_or_asked_about(deid, reported, kind):
    lost = []
    for text, start, end in slots(kind):
        reported(kind, start, end)
        spans, review = deid.detect_with_review(text)
        seen = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
        if not all(any(a <= i < b for a, b in seen) for i in range(start, end) if (text[i].isdigit() if kind == "PHONE" else text[i].isalnum())):      # "ext" may stay
            lost.append(text[:start] + "«" + text[start:end] + "»" + text[end:])
    assert lost == []


@pytest.mark.parametrize("kind", ["PATIENT", "PERSON", "CITY", "ORGANIZATION", "HOSPITAL", "MRN", "DATE", "STREET"])
def test_d59_the_second_check_asks_about_them_too(deid, reported, kind):
    lost = []
    for text, start, end in slots(kind):
        reported(kind, start, end)
        hits = deid._scan_output(deid.analyzer, text, [], 0.3, "model")
        if not any(h["start"] < end and start < h["end"] for h in hits):
            lost.append(text[:start] + "«" + text[start:end] + "»" + text[end:])
    assert lost == []


def verdict(rule, text, value):
    start = text.index(value)
    return rule(text, start, start + len(value))


@pytest.mark.parametrize("rule, text, value", [
    (name_verdict, "RN aware, will follow", "RN"), (name_verdict, "Case manager to call", "Case"), (name_verdict, "Ward round at 0900", "Ward"), (name_verdict, "RA lead: Abbott Tendril, serial", "Abbott Tendril"),
    (name_verdict, "started Skyla 13.5 mg", "Skyla") , (name_verdict, "labeled left forearm is a shave", "left forearm"), (name_verdict, "seen by PT today", "PT"),
    (place_verdict, "seen in Wound Care Clinic", "Wound Care Clinic"), (place_verdict, "sent to PACU stable", "PACU"), (place_verdict, "Siemens 1.5T magnet", "Siemens"), (place_verdict, "denied by Aetna", "Aetna"),
    (place_verdict, "American College of Rheumatology criteria", "American College of Rheumatology"), (place_verdict, "came from Poland in 1951", "Poland"), (place_verdict, "Rouyn-Noranda, QC J9X 5A1", "QC"),
    (place_verdict, "per health care proxy", "health care proxy"), (number_verdict, "Paged at 0322", "0322"), (number_verdict, "Dispatched 0412  On scene 0421", "0421"), (number_verdict, "Rm 412", "412"),
    (number_verdict, "lot 9N3YT", "9N3YT"), (number_verdict, "born in 1951", "1951"), (number_verdict, "age 70M here", "70M"), (number_verdict, "gave 1500 mL", "1500"),
    (date_verdict, "MMT 4/5 R quad", "4/5"), (date_verdict, "Berg 48/56", "48/56"), (date_verdict, "2-0 Vicryl", "2-0"), (date_verdict, "shock 2/2 E. coli bacteremia", "2/2"), (date_verdict, "pain 4/10 rest, 7/10 stairs", "7/10"),
])
def test_d59_what_is_proof(rule, text, value):
    assert verdict(rule, text, value) == HARMLESS


@pytest.mark.parametrize("rule, text, value, expected", [
    # a word both clinical and a name, alone
    (name_verdict, "Noted: Case. Plan", "Case", HELD), (name_verdict, "with Skyla today", "Skyla", HELD), (place_verdict, "with Lebanon, NH", "Lebanon", FOUND), (place_verdict, "lives in Peru", "Peru", HELD),
    (place_verdict, "spoke to Stryker", "Stryker", HELD), (place_verdict, "sent by Kaiser", "Kaiser", HELD), (place_verdict, "seen at Family Health Center", "Family Health Center", HELD),
    # a number without a unit, a short word in capitals
    (number_verdict, "for 4417 today", "4417", HELD), (number_verdict, "site 412 open", "412", HELD), (number_verdict, "noted 7731904", "7731904", FOUND), (place_verdict, "MGH records show", "MGH", HELD),
    (place_verdict, "films from MGH", "MGH", FOUND), (name_verdict, "Pt RD was seen", "RD", FOUND),
    # fractions and hyphens nothing measures
    (date_verdict, "visit moved 3-14", "3-14", HELD), (date_verdict, "since then 4/5", "4/5", FOUND), (date_verdict, "born 3/49", "3/49", FOUND), (date_verdict, "improving, seen by Pain 3/10", "3/10", HARMLESS),
])
def test_d59_what_is_none(rule, text, value, expected):
    assert verdict(rule, text, value) == expected


@pytest.mark.parametrize("text, thing", [
    ("Hartmann seen in clinic", "Hartmann seen"), ("Addison noted at bedside", "Addison"), ("Henderson's ulcer is smaller", "Henderson's ulcer"), ("Kelly's procedure went well", "Kelly's procedure"),
    ("Grace Hartmann stain", "Grace Hartmann"), ("Allen's test results are back", "Allen's test"),
])
def test_d59_an_eponym_that_may_be_a_person_is_doubtful(text, thing):
    at = text.index(thing)
    assert any(a <= at < b for a, b in doubtful_ranges(text)), (doubtful_ranges(text), clinical_ranges(text))
    assert not any(a <= at < b for a, b in clinical_ranges(text)), clinical_ranges(text)


def test_d59_scales_that_are_surnames_count_only_with_a_value_the_scale_has():
    for text in ("Braden 18", "Morse 45", "Katz 6", "Berg 47", "Bishop score 8"):
        assert clinical_ranges(text), text
    for text in ("Katz 67F", "Bishop, 82", "Berg 72", "Braden 45", "Norton 81 yo", "Morse 45M"):
        assert not clinical_ranges(text), text


def test_d59_the_lists_of_clinical_words_know_which_of_them_are_names():
    """A word added to a list that is somebody's name belongs in NAMESAKES as well."""
    listed = GENERIC_WORDS | {w.lower() for w in ACRONYMS} | MEDICINES | BRANDS
    common = """smith jones brown davis miller wilson moore taylor anderson thomas jackson white harris martin garcia robinson clark lewis lee walker hall allen young king wright hill scott green baker
    adams nelson carter mitchell roberts turner phillips campbell parker evans edwards collins stewart morris rogers reed cook morgan bell murphy bailey cooper cox howard ward peterson gray james watson
    brooks price bennett wood barnes ross henderson coleman jenkins perry powell long patterson hughes flores washington butler simmons foster bryant alexander russell griffin hayes case day short child page
    james john robert michael david mary linda susan karen nancy lisa betty helen sandra donna carol ruth sharon ana tia ada ida ira eva mia ed max min skyla mirena soma allegra""".split()
    assert (listed & set(common)) - NAMESAKES == set()


def test_d59_proven_and_doubtful_eponyms_never_overlap():
    text = "Hickman line in place, Hartmann seen, Romberg negative, McKeown noted, history of Barrett's. Kelly clamp. Richmond table."
    sure, doubt = eponym_ranges(text), doubtful_eponyms(text)
    assert sure and doubt and not any(a < d and c < b for a, b in sure for c, d in doubt)


# -- questions that proof in the text settles, and the people beside them -----------------------------------------------

@pytest.mark.parametrize("text, value", [
    ("Li-Fraumeni and Cowden syndromes", "Cowden"), ("Sylvian fissures symmetric.", "Sylvian"), ("murmur, Marfan habitus", "Marfan"), ("No Todd paralysis.", "Todd"),
    ("Mild Binswanger type change.", "Binswanger"), ("second Spitz nevus; first excised", "Spitz"), ("hypocalcemia (Chvostek, Trousseau) and bleeding", "Trousseau"),
    ("IOP 14/16 Goldmann. Pupils round.", "Goldmann"), ("Epworth 17/24. Cheyne-Stokes seen.", "Epworth"), ("99214  Office visit", "99214"), ("Medihoney to the wound.", "Medihoney"),
    ("AVF L arm, good thrill. Follow up.", "good thrill"), ("after 3 days of melena. He had been well", "melena"), ("Pt from the shelter (sober living), would like to stay", "sober living"),
    ("Seen for hand lac. Tdap given", "hand lac"), ("Rec: carbo/Taxol x6, then observe", "carbo/Taxol"), ("Desires Mirena postplacental.", "Mirena"),
    ("Father: unknown. Infant's name", "unknown"), ("Born at term, Apgars 7/9. Fed well", "Apgars"), ("A Hemovac was left. EBL 350.", "Hemovac"),
    ("HOCM s/p Morrow myectomy last fall", "Morrow"), ("Holter: 3 beats NSVT.", "Holter"), ("prone on the Jackson table. Draped", "Jackson"), ("retired, w/ HOCM since then", "HOCM"),
    ("On trial NRG-GY023. Stable.", "NRG-GY023"), ("Fluids D5 1/2 NS @ 100 overnight", "D5 1/2 NS @ 100"), ("next BMP 0400 by lab", "0400"), ("Sutured 4-0 Ethilon x5. Dressed", "4-0 Ethilon x5")])
def test_d59_what_proof_settles_is_not_asked_about(deid, reported, text, value):
    start = text.index(value)
    for kind in ("ID",) if value[-1].isdigit() else ("PERSON", "CITY"):
        reported(kind, start, start + len(value))
        spans, review = deid.detect_with_review(text)
        assert not spans and not review
        assert not deid._scan_output(deid.analyzer, text, [], 0.3, "model")


@pytest.mark.parametrize("text, value", [
    ("Pt list (Thomas, Allen) seen.", "Thomas, Allen"), ("Todd seen in clinic", "Todd"), ("Robert Friedman II was seen", "Friedman II"), ("Friedman 3 days post-op", "Friedman"),
    ("Baker gastrectomy scheduled", "Baker"), ("Baker fracture pinned", "Baker"), ("Wells filter placed", "Wells"), ("Bartter osteotomy planned", "Bartter"), ("Murphy fistula closed", "Murphy"),
    ("Rose consulted, d/w Dr. Mastro", "Rose"), ("Father: Unger, 41", "Unger"), ("Holter: will call back", "Holter"), ("retired from HOCM Foods", "HOCM Foods"), ("504 Bui, Hoa s/p Whipple", "Bui, Hoa"), ("Morrow seen in clinic", "Morrow"), ("d/w Holter, agrees", "Holter"), ("Jackson in the waiting room", "Jackson"), ("Seen by Hashimoto today.", "Hashimoto"), ("Per Parkinson, continue.", "Parkinson"), ("PCP: Parkinson", "Parkinson"), ("Attending: Hashimoto\nPlan as above", "Hashimoto")])
def test_d59_a_person_with_the_name_of_a_disease_is_hidden_or_asked_about(deid, reported, text, value):
    start = text.index(value)
    reported("PERSON", start, start + len(value))
    spans, review = deid.detect_with_review(text)
    assert any(s.start < start + len(value) and start < s.end for s in spans) or any(r["start"] < start + len(value) and start < r["end"] for r in review)
    assert deid._scan_output(deid.analyzer, text, [], 0.3, "model")


@pytest.mark.parametrize("text, value, kind", [
    ("Spoke with mr good today", "good", "PERSON"), ("Contact: hand", "hand", "PERSON"), ("Pt lives in Melena", "Melena", "CITY"), ("Chart 0400 pulled", "0400", "ID"),
    ("Badge 4-0 7731904 x5", "7731904 x5", "ID"), ("Desires Mirena Lopez as proxy", "Mirena Lopez", "PERSON")])
def test_d59_the_same_words_as_a_name_or_a_number_are_not_dropped(deid, reported, text, value, kind):
    start = text.index(value)
    reported(kind, start, start + len(value))
    spans, review = deid.detect_with_review(text)
    assert spans or review


@pytest.mark.parametrize("text", ["hypothyroid (Hashimoto), stable", "PMH: Parkinson, HTN", "Mother has Parkinson.", "Pt with Hashimoto on levothyroxine", "evaluated for Parkinson by neuro"])
def test_d43_a_disease_named_alone_is_still_a_disease(deid, reported, text):
    value = "Parkinson" if "Parkinson" in text else "Hashimoto"
    reported("PERSON", text.index(value), text.index(value) + len(value))
    spans, review = deid.detect_with_review(text)
    assert not spans and not review


@pytest.mark.parametrize("text, value, kind", [
    ("Lab hours are 7-4 at our entrance.", "7-4", "DATE"), ("Rx 7767685 for Lantus 22 units qhs written by Dr. Yolanda Marsh", "22 units qhs written by Dr", "STREET"),
    ("SVD of viable infant at 14:07 by Dr. E. Marsh", "14:07 by Dr", "STREET"), ("2/2/2025\n\nDear Dr. Hanley,\n\nThank you", "Dear Dr", "STREET"), ("spoke with Dr. Hanley", "with Dr", "STREET"),
    ("Dear Dr. [DOCTOR_7KQ2],", "Dear Dr", "STREET"), ("DEAR DR. HANLEY:", "DEAR DR", "STREET"), ("I rec0mmend MRI of the spine", "rec0mmend", "USERNAME"), ("L4-5 disc bulge. Haglund deformity. Stable", "Haglund", "PERSON"),
    ("PPD 1 fundus firm, lochia scant", "fundus firm", "ORGANIZATION"), ("Unit: 4 West\nBed 3", "West", "LOCATION")])
def test_d59_more_that_proof_settles(deid, reported, text, value, kind):
    start = text.index(value)
    reported(kind, start, start + len(value))
    spans, review = deid.detect_with_review(text)
    touched = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    assert not any(a < start + len(value) and start < b for a, b in touched)


@pytest.mark.parametrize("text, value, kind", [
    ("Next visit 7-4 at noon", "7-4", "DATE"), ("lives at 22 Cedar Dr. Yolanda drives", "22 Cedar Dr", "STREET"), ("lives at 22 cedar Dr. Yolanda drives", "22 cedar Dr", "STREET"), ("on Cedar Dr. She walks", "Cedar Dr", "STREET"), ("login r0sam1 reset", "r0sam1", "USERNAME"), ("Haglund called today", "Haglund", "PERSON"),
    ("Moved to West last year", "West", "CITY"), ("Works for Leica in Buffalo", "Leica", "ORGANIZATION")])
def test_d59_and_what_it_does_not(deid, reported, text, value, kind):
    start = text.index(value)
    reported(kind, start, start + len(value))
    spans, review = deid.detect_with_review(text)
    touched = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    assert any(a < start + len(value) and start < b for a, b in touched)


# -- a surname beside what every patient has (found by the review of 1.6.0) -----------------------------------------------
SHORTHAND = ["{} positive for COVID, moved to isolation.", "{} negative for influenza, discharged.", "{}'s negative for flu.", "{} dressing changed at 0900.",
             "{} drain pulled.", "{} bypass on Tuesday.", "{} incision clean and dry.", "{} catheter removed.", "{} tube clamped.", "{} procedure moved to Friday.",
             "{} excision went well.", "{} shunt revised.", "{} collar off for meals."]
ORDINARY = {"child"}                                      # "Child dressing changed at 0900"


@pytest.mark.parametrize("line", SHORTHAND)
def test_d59_a_surname_beside_what_every_patient_has_is_never_left_without_a_question(deid, reported, line):
    lost = []
    for name in sorted(EVERYDAY_EPONYMS - ORDINARY):
        noun = line.split("{}")[1].split()[0].strip(".,")
        if own_noun(name, noun):
            continue
        text = line.replace("{}", name.capitalize())
        reported("PATIENT", 0, len(name))
        spans, review = deid.detect_with_review(text)
        if not any(s.start < len(name) for s in spans) and not any(r["start"] < len(name) for r in review):
            lost.append(text)
    assert not lost, lost


@pytest.mark.parametrize("text, name", [
    ("Told NG to stop aspirin.", "NG"), ("Spoke with NG about the results.", "NG"),
    ("Anna March, 54, presents with cough.", "March"), ("Li Sun 12 Rm, awaiting transport.", "Sun"), ("Mei Jun 45, no acute distress.", "Jun"),
    ("Pump site changed by Abbott.", "Abbott"), ("Pump settings reviewed with Baxter.", "Baxter"),
])
def test_d59_a_name_that_is_an_abbreviation_a_month_or_a_maker_too_is_asked_about(deid, reported, text, name):
    first = text[:text.index(name)].split()
    start = text.index(name) if name in ("NG", "Abbott", "Baxter") else 0
    reported("PATIENT" if first and first[0] != "Pump" else "ORGANIZATION", start, text.index(name) + len(name))
    spans, review = deid.detect_with_review(text)
    at = text.index(name)
    assert any(s.start <= at < s.end for s in spans) or any(r["start"] <= at < r["end"] for r in review)


@pytest.mark.parametrize("text", ["Kelly clamp applied.", "Allen test normal.", "Murphy sign positive.", "Murphy's sign negative.", "Foley catheter in place.", "Foley removed at 0600.",
                                  "Jackson-Pratt drain x2.", "Jackson Pratt drain x2.", "Thomas splint applied.", "Hickman line flushed.", "Hartmann procedure 2019.", "Ivor Lewis esophagectomy.",
                                  "Salem sump to suction.", "Hoffmann positive bilaterally.", "Speed's negative.", "NG tube to suction.", "Glasgow score 15.", "Braden scale 18."])
def test_d59_what_carries_the_name_as_its_own_is_still_no_question(deid, reported, text):
    end = len(re.match(r"[\w-]+(?:'s)?(?: (?:Pratt|Lewis))?", text).group())
    reported("PATIENT", 0, end)
    spans, review = deid.detect_with_review(text)
    assert not spans and not review, (spans, review)


@pytest.mark.parametrize("kind, text, value", [
    # a record number before a word that could be a unit
    ("MRN", "Okafor 20417763 MS follow-up", "20417763"), ("MRN", "Refill for 8841920 tabs mailed", "8841920"), ("MRN", "Pt 20417763 x-ray today", "20417763"), ("MRN", "Okafor, cat 20417763, bird", "20417763"),
    ("ID", "Wristband verified by 1518", "1518"),
    # a visit's date between a scale and its score, or on a scale that has no such total
    ("DATE", "Berg 4/12 44/56, steady", "4/12"), ("DATE", "Epworth 6/24 9", "6/24"), ("DATE", "MoCA 3/30 24/30", "3/30"), ("DATE", "TUG 6/10 12 s", "6/10"), ("DATE", "GAD-7 8/12 9", "8/12"), ("DATE", "PHQ-9 3/15 11, better", "3/15"), ("DATE", "FIM 5/18 better", "5/18"), ("DATE", "ROM 6/28 full", "6/28"),
    ("DATE", "Fell 2/2 at home, seen 2/5", "2/2"), ("DATE", "Ill 2/2 pneumonia, films 2/7", "2/2"),
    # a clinical word that speaks, calls or signs
    ("PERSON", "Reviewed with RAI and family", "RAI"), ("PERSON", "RAI called about the form", "RAI"), ("PERSON", "Consented by MI at 0800", "MI"), ("ORGANIZATION", "Consented by MI on admission", "MI"), ("HOSPITAL", "MAC called with questions", "MAC"), ("PERSON", "MI, his brother, was present", "MI"), ("PERSON", "Son MAC will drive", "MAC"),
    ("PERSON", "Seen by Im yesterday", "Im"), ("PERSON", "Letter from Po received", "Po"), ("PERSON", "Carbo called, wants results", "Carbo"), ("PERSON", "Aide Evista bathes her", "Evista"), ("PERSON", "Savella says it hurts", "Savella"),
    ("PERSON", "Bone agrees with the plan", "Bone"), ("PERSON", "Board, Alma was seen", "Board"),
    ("PERSON", "Foley removed his IV again", "Foley"), ("PERSON", "Foley discontinued her meds", "Foley"), ("PERSON", "Hickman removed the bandage", "Hickman"), ("PERSON", "Bovie called about results", "Bovie"), ("PERSON", "Snellen here for follow-up", "Snellen"),
    ("PERSON", "Kerley B, 71M, cough", "Kerley"), ("PERSON", "Holter: no show", "Holter"),
    # a maker with somebody else's device, or with a knee
    ("PERSON", "Siemens, insulin teaching repeated", "Siemens"), ("PERSON", "Zimmer knee pain is worse", "Zimmer"), ("PERSON", "Stryker hip pain, wants injection", "Stryker"),
])
def test_d59_clinical_looking_and_still_somebodys(deid, reported, kind, text, value):
    at = text.index(value)
    reported(kind, at, at + len(value))
    spans, review = deid.detect_with_review(text)
    seen = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    assert all(any(a <= i < b for a, b in seen) for i in range(at, at + len(value)))


@pytest.mark.parametrize("kind, text, value", [
    ("MRN", "heparin 25000 units", "25000"), ("MRN", "platelets 150000 /uL", "150000"), ("MRN", "vitamin D 50000 IU weekly", "50000"), ("MRN", "grew 100000 CFU/mL", "100000"), ("MRN", "gave 1500 mL", "1500"),
    ("ID", "NPO by 0600", "0600"), ("DATE", "Berg 48/56, steady", "48/56"), ("DATE", "Epworth 6/24, better", "6/24"), ("DATE", "MMT 4/5 5/5 throughout", "4/5"), ("DATE", "Barthel 10/20 at discharge", "10/20"), ("DATE", "PHQ-9 14/27", "14/27"), ("DATE", "GAD-7 9/21, stable", "9/21"),
    ("DATE", "shock 2/2 sepsis, on pressors", "2/2"), ("PERSON", "PCP called with results", "PCP"), ("PERSON", "Discussed with GI and ID", "GI"), ("PERSON", "EMS says he fell", "EMS"), ("PERSON", "Taking Evista daily", "Evista"),
    ("PERSON", "Bone density normal", "Bone"), ("PERSON", "Foley removed at 0600", "Foley"), ("PERSON", "Hickman removed, tip intact", "Hickman"), ("PERSON", "Kerley B lines seen", "Kerley"), ("PERSON", "Zimmer knee implant intact", "Zimmer"),
    ("PERSON", "NG tube to suction", "NG"), ("PERSON", "Meds given IM and PO", "PO"),
])
def test_d59_clinical_and_nobodys_stays_as_written(deid, reported, kind, text, value):
    at = text.index(value)
    reported(kind, at, at + len(value))
    spans, review = deid.detect_with_review(text)
    assert not any(s.start <= at < s.end for s in spans) and not any(r["start"] <= at < r["end"] for r in review), (spans, review)


# -- answers on a form: hiding "N" changes what the note says -----------------------------------------------------------
@pytest.mark.parametrize("kind", ["PERSON", "CITY"])
@pytest.mark.parametrize("text, value", [("Smoker: [ ] Y [x] N", "Y"), ("Smoker: [ ] Y [x] N", "N"), ("( ) M ( ) F", "F"), ("Tobacco use:  Y  N", "Y  N"), ("Interpreter: N", "N"), ("Pain? N", "N"),
                                         ("☐ Y ☒ N", "N"), ("Falls: Y / N", "Y / N")])
def test_r4_5_an_answer_on_a_form_stays(deid, reported, kind, text, value):
    at = text.rindex(value)
    reported(kind, at, at + len(value))
    spans, review = deid.detect_with_review(text)
    assert not spans and not review, (spans, review)


@pytest.mark.parametrize("text, value", [("Seen with Y, her sister", "Y"), ("Middle initial: N", "N"), ("MI: M", "M"), ("Name: F", "F"), ("Initials: J.K.", "J.K."), ("Interpreter: Nadia", "Nadia")])
def test_r4_5_a_letter_for_a_person_does_not(deid, reported, text, value):
    at = text.index(value)
    reported("PERSON", at, at + len(value))
    spans, review = deid.detect_with_review(text)
    assert any(s.start <= at < s.end for s in spans) or any(r["start"] <= at < r["end"] for r in review)


@pytest.mark.parametrize("kind, text, value", [("ORGANIZATION", "Plan: recheck CBC and LFTs in 8 weeks.", "LFTs"), ("PERSON", "ABGs and EKGs reviewed", "ABGs"), ("ORGANIZATION", "ADLs intact", "ADLs"),
                                               ("USERNAME", "prior_mrn: none", "prior_mrn"), ("USERNAME", "visit_date", "visit_date"), ("USERNAME", "patient_first_name", "patient_first_name")])
def test_r4_5_plural_abbreviations_and_the_names_of_fields_stay(deid, reported, kind, text, value):
    at = text.index(value)
    reported(kind, at, at + len(value))
    spans, review = deid.detect_with_review(text)
    assert not any(s.start <= at < s.end for s in spans) and not any(r["start"] <= at < r["end"] for r in review), (spans, review)
    assert not deid._scan_output(deid.analyzer, text, [], 0.3, "model")


@pytest.mark.parametrize("kind, text, value", [("USERNAME", "portal login rosa_d today", "rosa_d"), ("USERNAME", "login will_case", "will_case"), ("USERNAME", "user grace_hall", "grace_hall"), ("PERSON", "Seen by Ngs yesterday", "Ngs")])
def test_r4_5_a_login_made_of_names_does_not(deid, reported, kind, text, value):
    at = text.index(value)
    reported(kind, at, at + len(value))
    spans, review = deid.detect_with_review(text)
    assert any(s.start <= at < s.end for s in spans) or any(r["start"] <= at < r["end"] for r in review)


# -- a kind of patient is nobody (D-65): "New patient" in a Visit type column was hidden as a person called New -------
@pytest.mark.parametrize("text,value", [
    ("New patient", "New"), ("NEW PATIENT", "NEW"), ("Established patient", "Established"), ("Est. pt", "Est."),
    ("Existing Patient", "Existing Patient"), ("Visit type: New patient", "New"), ("Returning patients", "Returning"),
    ("Established patient, seen today.", "Established"), ("Walk-in patient", "Walk-in")])
def test_d65_a_kind_of_patient_is_nobody(text, value):
    at = text.index(value)
    assert name_verdict(text, at, at + len(value)) == HARMLESS


@pytest.mark.parametrize("text,value", [
    ("Ms. New patient of Dr. Lee", "New"), ("John New patient since 2019", "John New"), ("Seen today: New, patient of Dr. Lee", "New"),
    ("Patient: New", "New"), ("Patient name: New Patient", "New"), ("Young patient", "Young"), ("Told New about it", "New"),
    ("Newman patient", "Newman"), ("New Patience", "New Patience")])
def test_d65_somebody_called_new_is_still_found(text, value):
    at = text.index(value)
    assert name_verdict(text, at, at + len(value)) != HARMLESS
