"""Numbers after the word that names them, with no colon between, and text damaged by a scanner or a hurried hand
(2026-12-22, R4.4; deid/chart_patterns.py, deid/misread.py). «» marks what must be hidden or asked about. Rules
only: with calls of the models shared between lines (D-58) they carry what is plainly labelled. Synthetic data only."""
import pytest

from deid.misread import mended, mended_lines
from deid.pipeline import DeidConfig, Deidentifier
from deid.taxonomy import CLINICAL_TERMS

LABELLED = [
    "MRN «7731904»", "mrn «77-31904»", "MR «7731904»", "UR «0448812»", "URN «4488120»", "NHS «943 476 5919»", "NHS no «9434765919»", "CHI «0101501234»", "PHN «9876 543 210»",
    "chart «44-71-88»", "Chart ref «ZQ-77310»", "record «R4471882»", "file «F-4471»", "folder «88213»", "acct «4471882»", "account «88213-2»", "account «4471 8821 0093»",
    "invoice «INV-22048»", "inv «22048»", "bill «B4471-22»", "statement «4471882»", "claim «WC-26-00417»", "claim «26A447188»", "case «26-4471»", "case «WC 26 00417»",
    "encounter «88213447»", "enc «88213447»", "visit «00933412»", "CSN «100447188»", "FIN «44718821»", "HAR «447188»", "admission «A447188»", "episode «447188»",
    "order «447188»", "accession «S26-1177»", "acc «26-1177-04»", "specimen «SP26-01177»", "sample «GX-509457»", "requisition «Q447188»", "req «Q447-188»", "rx «6620914»",
    "Rx «66-20914»", "script «6620914»", "auth «A0099183»", "authorization «0099183»", "referral «R-88213»", "ref «88-213»", "reference «QX7P2L»", "confirmation «QX7P2L4»",
    "booking «QX7P2L»", "ticket «INC0044718»", "incident «IR-26-0417»", "tracking «9400111899»", "policy «XJP882140»", "policy «XJP-882-140»", "member «W4471882»",
    "subscriber «447-18-X2»", "group «00447-1»", "grp «G4471»", "plan «88210-447»", "cert «C447188»", "medicaid «4471882B»", "medicare «1EG4TE5MK73»",
    "card «4471 8821 0093 1120»", "passport «X1234567»", "permit «P-4471»", "license «D447-1882»", "lic «D4471882»", "registration «R44718»", "employee «44718»", "emp «E44718»",
    "badge «44712»", "student «20817745»", "patient «4471882»", "pt «4471882»", "client «C-4471»", "recipient «TX-44718»", "subject «014-022»", "participant «P0447»",
    "study «ST-0447»", "registry «447188»", "serial «BLR221187H»", "SN «68114402»", "s/n «4471A88»", "device «PM749078»", "implant «7734-A1192»", "pump «MM-447188»",
    "pacemaker «PZX204417S»", "generator «RNB595411H»", "unit «W0412 26 123456»", "bag «W0412261234»", "asset «ENG-04471»", "equipment «E-04471»", "plate «7ABC123»",
    "VIN «1HGCM82633A004352»", "locker «B-447»", "barcode «000447188»", "band «833590»", "wristband «88213447»", "bracelet «88213447»", "voucher «V-44718»", "form «F447188»",
    "document «D-2026-447»", "batch «B44718»", "Hosp No «447188»", "Ref No «GH/447/18»", "Our ref «JS/kl/44718»", "lab no «26:H4471»", "key «KX-4471»", "ID «WX 4471»",
    "trial id «NRG-GY-0447»", "unit no «44 71 88»",
]
DAMAGED = [
    "MRN 77319«O4»", "MRN: «773l9O4»", "MRN «7731B04»", "DOB «0l/l2/l958»", "DOB: «O3/O9/1961»", "D0B «12/O1/58»", "DOB «03-l4-1958»", "DOB «03.l4.1958»", "seen «0ct 12, 2025»",
    "«N0v 3, 2025»", "on «Ju1y 4»", "«0ctober 2025»", "«Apri1 9»", "Ph «2l7-555-0l64»", "Tel (2l7) «555-O164»", "Phone: «217-555-O1B4»", "SSN «447-l8-82I3»", "SSN «44718B213»",
    "acct «44718B2»", "Member ID «W447l882»", "Dr. «0kafor»", "Dr «Wh1tlock»", "Patient: «De1gado, R0sa»", "Patient: «R0sa Delgado»", "Name: «Ngoz1 0kafor»",
    "Re: «Hami1ton, Grace»", "Dear Mrs. «Va1dez»", "Mr. «5mith»", "Attending: «Kowa1czyk»", "cc: Dr. «Petr0ssian»", "Age «9l»", "zip «O2139»", "Boston, MA «O2139»",
    "Dayton, OH «4540Z»", "NPI «l285603377»", "Claim # «LS-O418832»", "Rx «66209l4»", "Name\tDOB\n«R0sa De1gado»\t«0l/l2/l958»", "Patient\tMRN\n«0kafor, Ngozi»\t«773l904»",
    "«0kafor, Ngozi»\t03/02/1958\t4471882", "signed «J0rge Ruiz», RN",
    "Provider: «J0hn A1varez», MD", "a «9l»-year-old man", "«N9uyen, Minh» | 7731904",
]


@pytest.fixture(scope="module")
def deid():
    return Deidentifier(DeidConfig(engines=("rules",), allow_list=tuple(CLINICAL_TERMS)))


def left_visible(deid, marked: str) -> list[str]:
    text, wanted = marked, []
    while "«" in text:
        start = text.index("«")
        text = text.replace("«", "", 1)
        end = text.index("»")
        text = text.replace("»", "", 1)
        wanted.append((start, end))
    spans, review = deid.detect_with_review(text)
    seen = [(s.start, s.end) for s in spans] + [(r["start"], r["end"]) for r in review]
    return [text[a:b] for a, b in wanted if not all(any(p <= i < q for p, q in seen) for i in range(a, b) if text[i].isalnum())]


@pytest.mark.parametrize("marked", LABELLED)
def test_r4_4_a_number_after_the_word_that_names_it(deid, marked):
    assert left_visible(deid, marked) == []


@pytest.mark.parametrize("marked", DAMAGED)
def test_r4_4_letters_for_figures_and_figures_for_letters(deid, marked):
    assert left_visible(deid, marked) == []


@pytest.mark.parametrize("text", [
    "visit 3 of 12", "order 2 units PRBC", "report from 2024", "plan 500 mg daily", "test 1200 mL given", "chart review 2019-2021", "group 2 heart block", "form 10 reps", "record high 104.2 F",
    "vitamin B12 1000 mcg", "T4 1.2 and T3 0.9", "H1N1 vaccine", "HbA1c 7.4%", "L4-5 fusion", "S1-S2 split", "Q12H x2d", "for 5days", "10mL flush", "CD4 450", "2L NC", "SpO2 98%", "ICD S72.001A noted", "OD l/l", "SOB x2",
])
def test_r4_5_what_is_neither_a_number_of_anybody_nor_damage_stays(deid, text):
    spans, review = deid.detect_with_review(text)
    assert not spans and not review, ([text[s.start:s.end] for s in spans], [text[r["start"]:r["end"]] for r in review])


def test_r4_4_mending_keeps_every_place():
    text = "Dr. 0kafor saw R0sa De1gado on O7/11/1952,\nMRN 77319O4. Vitamin B12, H1N1, 5days, x2d, 2L."
    sound = mended(text)
    assert len(sound) == len(text) and "Dr. Okafor saw Rosa Delgado on 07/11/1952" in sound and "7731904" in sound
    assert "H1N1, 5days, x2d, 2L." in sound
    assert mended_lines("sound text\nwith 10 mg and B12\n") == [] or mended_lines("sound text\nwith 10 mg\n") == []


def test_r4_4_a_damaged_cell_is_read_with_the_header_of_its_table():
    text = "Notes\nPatient\tMRN\nRosa Lee\t7731904\n0kafor, Ngozi\t773l904\n"
    offset, lead, line = mended_lines(text)[0]
    assert line.startswith("Patient\tMRN\n") and text[offset + lead:].startswith("0kafor") and line[lead:].startswith("Okafor")
