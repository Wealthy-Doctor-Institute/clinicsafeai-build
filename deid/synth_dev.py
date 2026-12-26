"""Development set: the document kinds the other invented sets lack, with gold answers (2026-12-22).

`deid/synth.py` and `deid/synth_holdout.py` have twelve short, tidy templates with American names. Real
charts hold operative, pathology and radiology reports, appeals, portal threads, handoffs, dictation
without punctuation, notes in capitals, scanned text with misread letters, tables pasted as text and
Canadian documents, with names of many origins and clinical words that look like names. This module
writes those. It is the set the rules are developed against, so its score is no measure of unseen notes.

A note is written with the marks of `deid/synth_tricky.py`: {TYPE:text} an identifier, [[text]] a
look-alike that must stay as written, ((text)) not scored. Every value is invented.
"""

from __future__ import annotations

import random
import re
from datetime import date, timedelta

from .synth import REFERENCE_DATE, _strftime
from .synth_tricky import TrickyCase, parse

# -- people --------------------------------------------------------------------------------------------
# Given names and surnames by origin, combined at random.
_PEOPLE: list[tuple[str, str]] = [
    ("Margaret Walter Dorothy Harold Tiffany Kyle Brenda Curtis Shannon Todd",
     "Pemberton Whitlock Ashcroft Langley Hargrove Tillman Bixby Sorrell Dunmore Kessler"),
    ("Siobhan Declan Aoife Cormac Fiona Hamish Maeve Alasdair", "O'Malley McGillicuddy MacDougall O'Rourke Gallagher Fitzgerald McIntyre Doherty"),
    ("Guadalupe Jesús Xochitl Ramón Marisol Ignacio Yolanda Efraín", "Castañeda Villaseñor Ibarra Zamora-Ruiz Quintanilla Echeverría Montoya Peña"),
    ("Thuy Minh Quang Linh Tuan Ngoc Huong Duc", "Nguyen Tran Pham Huynh Dang Vo Bui Truong"),
    ("Wei Xiuying Jianguo Meiling Haoran Lihua Zhen Yun", "Zhao Huang Ouyang Xu Cheung Liang Tsai Qiu"),
    ("Ji-woo Seung-min Eun-ji Hyun Min-jun Soo-jin", "Kwon Hwang Yoon Shin Bae Jeong"),
    ("Anjali Venkatesh Lakshmi Suresh Kavitha Rohit Meenakshi Arjun", "Subramaniam Chatterjee Iyengar Deshpande Krishnamurthy Banerjee Reddy Mehta"),
    ("Harpreet Gurdeep Jaspreet Manjit Simran Baljinder", "Dhaliwal Sandhu Grewal Gill Sidhu Brar"),
    ("Fatima Yusuf Layla Omar Khadija Tariq Noor Hassan", "Al-Masri Haddad El-Sayed Khoury Rahman Abdullah Nasser Qureshi"),
    ("Shirin Behrouz Parisa Dariush Nasrin Farhad", "Tehrani Hosseini Moghaddam Ghorbani Karimi Shirazi"),
    ("Chinedu Ngozi Oluwatobi Adaeze Ifeanyi Folasade Emeka", "Okonjo Nwosu Adebayo Eze Balogun Achebe Oyelaran"),
    ("Kwabena Abena Selam Dawit Tsion Yaw Hirut", "Asante Boateng Tesfaye Gebremariam Owusu Haile Mekonnen"),
    ("Agnieszka Krzysztof Svetlana Dmitri Oksana Zbigniew Ludmila", "Wojciechowski Szymańska Volkov Petrenko Ivanova Dąbrowski Kuznetsov"),
    ("Giuseppe Concetta Vincenzo Rosaria Matteo", "Esposito Mastroianni Bianchi De Luca Santangelo".replace("De Luca", "DeLuca")),
    ("Geneviève Étienne Marie-Claude Jean-François Océane Benoît", "Tremblay Bouchard-Lévesque Gagnon Desrosiers Beauchamp Thibodeau"),
    ("Joaquim Beatriz Thiago Fernanda", "Figueiredo Carvalho Gonçalves Nogueira"),
    ("Jürgen Annelise Pieter Saskia Heike", "Vandenberg Schönfeld Hoekstra Müller-Brandt Dijkstra"),
    ("Ingrid Bjørn Astrid Lennart Kerttu", "Sørensen Halvorsen Lindqvist Björklund Virtanen"),
    ("Maricel Rodrigo Ligaya Benigno", "Dimaculangan Bautista Macaraeg Pangilinan"),
    ("Kealani Keoni Leilani Makoa", "Kahananui Kealoha Kamakau Nakamura"),
    ("Haruki Yoshiko Takeshi Emi", "Watanabe Fujimoto Takahashi Ishikawa"),
    ("Mehmet Elif Emre Aylin", "Yılmaz Demirci Özdemir Aydın"),
    ("Konstantinos Despina Stavros Eleni", "Papadopoulos Vasilakis Karagiannis Economou"),
    ("Abdirahman Hodan Faduma Mahad", "Warsame Jama Abdi Farah"),
    ("Tyrell Keisha Darnell LaShawn Imani", "Broadnax Gaines Whitfield Pettway Mayfield"),
]
_CREDENTIALS = ["MD", "M.D.", "DO", "MD, PhD", "NP", "PA-C", "MD FACS", "MBBS"]
_NURSE = ["RN", "BSN, RN", "LPN", "RN-BC", "CNA"]
_ALLIED = ["PT, DPT", "OTR/L", "RD", "LCSW", "PharmD", "CCC-SLP", "RT(R)", "MSW"]
_RELATION = {"F": ["daughter", "wife", "mother", "sister", "niece", "granddaughter", "aunt"],
             "M": ["son", "husband", "father", "brother", "nephew", "grandson", "uncle"]}

# -- places and organisations ----------------------------------------------------------------------------
_TOWNS = ["Tuskaloma", "Eagle Pass", "Yreka", "Bemidji", "Truth or Consequences", "Port Townsend", "Ozark", "Kapaa",
          "Sault Ste. Marie", "Winnemucca", "Presque Isle", "St. Johnsbury", "Cut Bank", "Muleshoe", "Lake Placid", "Nogales",
          "Walla Walla", "Ypsilanti", "Los Alamos", "Fergus Falls", "New Bern", "Coeur d'Alene", "Hattiesburg", "Big Timber"]
_TOWNS_CA = [("Timmins", "ON"), ("Trois-Rivières", "QC"), ("Moose Jaw", "SK"), ("Kelowna", "BC"), ("Corner Brook", "NL"),
             ("Medicine Hat", "AB"), ("Miramichi", "NB"), ("Thunder Bay", "ON"), ("Rouyn-Noranda", "QC"), ("Flin Flon", "MB")]
_STATES = ["AL", "TX", "CA", "MN", "NM", "WA", "ID", "ME", "VT", "MT", "NC", "MI", "NY", "OH"]
_STATE_NAMES = ["Alabama", "Texas", "Minnesota", "New Mexico", "Washington", "Maine", "Vermont", "North Carolina", "Ohio"]
_COUNTIES = ["Beaufort County", "Koochiching County", "Washtenaw County", "Dona Ana County", "Terrebonne Parish", "Cass County"]
_STREETS = ["Larkspur Lane", "Old Mill Road", "W. Juniper Ave", "SE 14th Street", "County Road 9", "Kestrel Ct", "N Halsted St",
            "Pinecone Trail", "Avenue B", "Martin Luther King Jr. Blvd", "Route 66", "Sycamore Terrace", "E. 3rd St.", "Quail Hollow Dr"]
_HOSPITALS = ["St. Brendan's Hospital", "Mercy Ridge Medical Center", "Lakeshore Regional", "Cedar Hollow Memorial Hospital",
              "Providence Holy Family", "Tri-County General", "Our Lady of Sorrows Hospital", "Kootenai Valley Clinic",
              "University of Eastmoor Health", "Shriners Children's Eastmoor", "Blue Mesa Family Practice", "Harborview Heights"]
_FACILITIES = ["Maple Grove Nursing Home", "Sunrise Pointe Assisted Living", "Golden Years Care Center", "Willow Creek Rehab",
               "Bethany Lutheran Home", "The Birches Memory Care", "Oakmont Skilled Nursing Facility"]
_EMPLOYERS = ["Harlan Tool & Die", "Tyson Foods", "Bluebonnet Elementary School", "Delta Freight Lines", "Kowalski Roofing LLC",
              "Port of Duluth", "Sun Valley Unified School District", "Joe's Diner", "Amazon", "Ozark Poultry Inc.", "Fort Carson",
              "Piggly Wiggly", "Eastmoor Community College", "First Baptist Church of Ozark"]
_PAYERS = ["Aetna", "Blue Cross Blue Shield", "UnitedHealthcare", "Cigna", "Humana", "Medicaid", "Anthem"]

# -- clinical look-alikes, by use -----------------------------------------------------------------------
_OR_DEVICES = ["Jackson-Pratt drain", "Bookwalter retractor", "DeBakey forceps", "Kelly clamp", "Allis clamps", "Hasson trocar",
               "Weitlaner retractor", "Foley catheter", "Bovie electrocautery", "Penrose drain", "Mayo scissors", "Yankauer suction"]
_OR_EPONYMS = ["Trendelenburg position", "Pfannenstiel incision", "Calot's triangle", "Morison's pouch", "ligament of Treitz",
               "McBurney incision", "Gerota's fascia", "Hesselbach's triangle", "Kocher maneuver", "Scarpa's fascia"]
_OPERATIONS = ["Laparoscopic cholecystectomy", "Roux-en-Y gastric bypass", "Nissen fundoplication", "Whipple procedure",
               "Hartmann's procedure", "Total knee arthroplasty, right", "Lichtenstein repair, left inguinal hernia", "Ivor Lewis esophagectomy"]
_SUTURES = ["2-0 Vicryl", "3-0 Prolene", "4-0 Monocryl", "0 PDS", "2-0 Ethibond", "Dermabond"]
_STAINS = ["Gram", "Ziehl-Neelsen", "Masson trichrome", "Congo red", "PAS", "Giemsa", "Grocott", "Ki-67"]
_PATH_WORDS = ["Gleason score 3+4=7", "Fuhrman grade 2", "Breslow thickness 0.8 mm", "Clark level III", "Nottingham grade 2",
               "Ki-67 index 15%", "Reed-Sternberg cells", "Barrett's esophagus", "Hurthle cells", "Bethesda category IV"]
_RAD_WORDS = ["BI-RADS 2", "Bosniak II cyst", "Lung-RADS 3", "Kellgren-Lawrence grade 3", "Schmorl's nodes", "Baker's cyst",
              "Modic type 1 changes", "Hounsfield units", "Kerley B lines", "Hill-Sachs lesion", "Haglund deformity", "Swan-Ganz catheter"]
_HISTORY = ["Graves' disease", "Hashimoto thyroiditis", "Crohn's", "Bell's palsy", "Raynaud's", "Barrett's", "Parkinson's disease",
            "Ménière's disease", "Wolff-Parkinson-White", "von Willebrand disease", "Dupuytren's contracture", "Charcot foot",
            "Sjögren's", "Guillain-Barré syndrome", "Lewy body dementia", "Marfan syndrome", "Lynch syndrome"]
_SIGNS = ["Murphy's sign negative", "Homans' sign negative", "Romberg negative", "Babinski downgoing", "Lachman positive",
          "Straight leg raise negative", "Phalen's positive", "Tinel's positive", "Spurling negative", "Dix-Hallpike positive on the right"]
_SCORES = ["Braden 18", "Morse 45", "GCS 15", "PHQ-9 of 12", "MMSE 26/30", "NIHSS 4", "Apgars 8 and 9", "Wells 1.5",
           "CHA2DS2-VASc 3", "Mallampati II", "ASA III", "ECOG 1", "Child-Pugh B", "MELD-Na 14", "Karnofsky 80"]
_DRUGS = ["Lasix 40 mg", "Eliquis 5 mg BID", "metoprolol succinate 25 mg daily", "Zosyn 3.375 g IV q6h", "Norco 5/325",
          "Humira 40 mg q2wk", "Toradol 15 mg IV", "Lantus 22 units qhs", "gabapentin 300 mg TID", "Synthroid 88 mcg",
          "Ancef 2 g", "Coumadin 5 mg", "Tylenol #3", "vancomycin 1.25 g", "Percocet 5-325", "K-Dur 20 mEq", "Jardiance 10 mg"]
_VITALS = ["BP 128/76", "HR 72", "T 98.6", "RR 16", "SpO2 97% on RA", "Wt 82.4 kg", "BMI 31.2", "O2 2L NC"]
_LABS = ["Na 138", "K 4.1", "Cr 1.02", "Hgb 11.8", "WBC 9.4", "INR 2.3", "A1c 7.4%", "TSH 2.11", "lactate 1.8", "trop <0.01", "Plt 214"]
_DEPTS = ["Emergency Department", "Labor and Delivery", "Radiology", "Interventional Radiology", "Physical Therapy", "Medical Records",
          "Infectious Disease", "Pain Clinic", "Same Day Surgery", "Wound Care"]


class _Person:
    """One invented person: a given name, a surname, a middle initial and a sex for the pronouns."""

    def __init__(self, r: random.Random):
        given, family = r.choice(_PEOPLE)
        self.first, self.last = r.choice(given.split()), r.choice(family.split())
        self.mi, self.sex = r.choice("ABCDEFGHJKLMNPRSTW"), r.choice("FM")

    @property
    def full(self) -> str:
        return f"{self.first} {self.last}"

    @property
    def title(self) -> str:
        return "Ms." if self.sex == "F" else "Mr."


def _ordinal(n: int) -> str:
    return f"{n}{'th' if 11 <= n % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


class DevCorpus:
    def __init__(self, seed: int = 1):
        self.r = random.Random(f"dev-{seed}")

    # -- values ----------------------------------------------------------------------------------------
    def day(self, back: int = 900) -> date:
        return REFERENCE_DATE - timedelta(days=self.r.randint(1, back))

    def date(self, day: date | None = None, short: bool = True) -> str:
        """A marked date in one of the forms people write."""
        d = day or self.day()
        forms = [_strftime(d, f) for f in ("%m/%d/%Y", "%-m/%-d/%y", "%-m/%-d/%Y", "%B %-d, %Y", "%b %-d, %Y", "%d %b %Y",
                                           "%Y-%m-%d", "%d-%b-%Y", "%m-%d-%Y", "%A, %B %-d, %Y", "%b. %-d, %Y", "%d%b%Y", "%m.%d.%Y")]
        if short:
            forms += [_strftime(d, "%-m/%-d"), f"{d.strftime('%B')} {_ordinal(d.day)}", f"the {_ordinal(d.day)} of {d.strftime('%B')}",
                      _strftime(d, "%b %-d"), _strftime(d, "%m/%Y"), d.strftime("%B %Y")]
        return "{DATE:" + self.r.choice(forms) + "}"

    def dob(self) -> str:
        d = date(self.r.randint(1938, 2008), self.r.randint(1, 12), self.r.randint(1, 28))
        return "{DATE:" + _strftime(d, self.r.choice(["%m/%d/%Y", "%-m/%-d/%Y", "%b %-d, %Y", "%Y-%m-%d", "%m-%d-%y", "%d %B %Y"])) + "}"

    def phone(self, kind: str = "PHONE") -> str:
        r = self.r
        a, b, c = r.randint(201, 989), r.randint(200, 999), r.randint(0, 9999)
        form = r.choice(["({a}) {b}-{c:04d}", "{a}-{b}-{c:04d}", "{a}.{b}.{c:04d}", "{a} {b} {c:04d}", "+1 ({a}) {b}-{c:04d}", "({a}){b}-{c:04d}"])
        return f"{{{kind}:{form.format(a=a, b=b, c=c)}}}"

    def number(self, digits: int) -> str:
        return str(self.r.randint(10 ** (digits - 1), 10 ** digits - 1))

    def mrn(self) -> str:
        return "{MRN:" + self.r.choice([self.number(7), self.number(8), "E" + self.number(7), "00" + self.number(6),
                                         f"{self.number(3)}-{self.number(2)}-{self.number(4)}", "MR" + self.number(6)]) + "}"

    def street(self) -> str:
        r = self.r
        unit = r.choice(["", "", "", f", Apt {r.randint(1, 40)}{r.choice('ABCD')}", f" #{r.randint(1, 400)}", f", Unit {r.randint(1, 30)}"])
        return "{STREET:" + f"{r.randint(1, 19999)} {r.choice(_STREETS)}{unit}" + "}"

    def town(self) -> str:
        return "{CITY:" + self.r.choice(_TOWNS) + "}"

    def address(self) -> str:
        return f"{self.street()}, {self.town()}, (({self.r.choice(_STATES)})) {{ZIP:{self.r.randint(10000, 99399)}}}"

    def person(self) -> _Person:
        return _Person(self.r)

    def doctor(self, p: _Person | None = None) -> str:
        """A clinician as notes name one: titled, with credentials, surname first, or an initial."""
        p, r = p or self.person(), self.r
        return r.choice([f"Dr. {{DOCTOR:{p.last}}}", f"Dr. {{DOCTOR:{p.full}}}", f"{{DOCTOR:{p.full}}}, {r.choice(_CREDENTIALS)}",
                         f"{{DOCTOR:{p.last}, {p.first}}}, MD", f"Dr. {{DOCTOR:{p.first[0]}. {p.last}}}", f"{{DOCTOR:{p.first} {p.mi}. {p.last}}}, MD"])

    def nurse(self) -> str:
        p, r = self.person(), self.r
        return r.choice([f"{{DOCTOR:{p.full}}}, {r.choice(_NURSE)}", f"{{DOCTOR:{p.first}}} RN", f"{{DOCTOR:{p.first} {p.last[0]}.}}, RN",
                         f"RN {{DOCTOR:{p.last}}}"])

    def relative(self, p: _Person, possessive: str | None = None) -> str:
        """A relative of `p` in running text: "her daughter Ana", "son (Minh)", "wife, Rosa Peña,"."""
        r, k = self.r, self.person()
        his = possessive or ("her" if p.sex == "F" else "his")
        word = r.choice(_RELATION[k.sex])
        same = f"{k.first} {p.last}"
        name = r.choice([k.first, same, k.full])
        return r.choice([f"{his} {word} {{PERSON:{name}}}", f"{his} {word}, {{PERSON:{name}}},", f"{his} {word} ({{PERSON:{name}}})",
                         f"{{PERSON:{name}}} ({word})", f"{{PERSON:{name}}}, {his} {word},"])

    def pick(self, items: list[str], n: int, sep: str = ", ", trap: bool = False) -> str:
        chosen = self.r.sample(items, n)
        return sep.join(f"[[{c}]]" if trap else c for c in chosen)

    def trap(self, items: list[str]) -> str:
        return f"[[{self.r.choice(items)}]]"

    # -- documents ---------------------------------------------------------------------------------------
    def operative(self) -> str:
        r, p, s = self.r, self.person(), self.person()
        d = self.day()
        op = self.trap(_OPERATIONS)
        head = r.choice([
            f"OPERATIVE REPORT\n\nPATIENT NAME: {{PATIENT:{p.last.upper()}, {p.first.upper()}}}\nMRN: {self.mrn()}\nDATE OF OPERATION: {self.date(d, False)}\n"
            f"SURGEON: {{DOCTOR:{s.full}}}, MD\nASSISTANT: {self.doctor()}\nANESTHESIA: General endotracheal, {self.doctor()}\n",
            f"Operative Note\nPatient: {{PATIENT:{p.full}}}   Med Rec #: {self.mrn()}\nDate of Surgery: {self.date(d, False)}\nPrimary Surgeon: {self.doctor(s)}\n"
            f"First Assist: {{DOCTOR:{self.person().full}}}, PA-C\nCirculator: {self.nurse()}\n"])
        body = (f"\nPREOPERATIVE DIAGNOSIS: Symptomatic cholelithiasis.\nPOSTOPERATIVE DIAGNOSIS: Same.\nPROCEDURE: {op}.\n"
                f"ESTIMATED BLOOD LOSS: {r.randint(10, 400)} mL.\nDRAINS: {self.trap(_OR_DEVICES)}.\nCOMPLICATIONS: None.\n\n"
                f"INDICATIONS: {p.title} {{PATIENT:{p.last}}} is a {r.randint(25, 88)}-year-old with recurrent pain referred by {self.doctor()} of {{HOSPITAL:{r.choice(_HOSPITALS)}}}. "
                f"Risks were reviewed with the patient and {self.relative(p)}\n\n"
                f"DESCRIPTION OF PROCEDURE: The patient was placed in {self.trap(_OR_EPONYMS)}. A {self.trap(_OR_DEVICES)} was placed. "
                f"The {self.trap(_OR_EPONYMS)} was identified. Hemostasis was obtained with [[Bovie]] and the skin closed with {self.trap(_SUTURES)}. "
                f"{self.trap(_DRUGS)} was given. Counts were correct.\n\n")
        sign = r.choice([
            f"{{DOCTOR:{s.full}}}, MD\nD: {self.date(d, False)} T: {self.date(d + timedelta(days=1), False)}\nJob #: {{ID:{self.number(8)}}}\n",
            f"Dictated by: {{DOCTOR:{s.full}}}, MD\nTranscribed: {self.date(d, False)} 14:22\ncc: {self.doctor()}\n"])
        return head + body + sign

    def pathology(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        acc = f"{{ID:{r.choice(['S', 'SP', 'C', 'N'])}{r.choice(['', '-'])}{r.randint(20, 26)}-{r.randint(1000, 99999)}}}"
        who = self.person()
        return (f"SURGICAL PATHOLOGY REPORT\nAccession #: {acc}\nPatient: {{PATIENT:{p.last}, {p.first} {p.mi}}}\nDOB: {self.dob()}  Sex: {p.sex}\n"
                f"Submitting Physician: {self.doctor()}\nCollected: {self.date(d, False)}  Received: {self.date(d, False)}\n\n"
                f"FINAL DIAGNOSIS:\nA. Skin, left forearm, shave biopsy: Basal cell carcinoma.\nB. Prostate, needle core: Adenocarcinoma, {self.trap(_PATH_WORDS)}.\n"
                f"COMMENT: {self.trap(_PATH_WORDS)} noted. {self.trap(_STAINS)} stain is negative.\n\n"
                f"GROSS DESCRIPTION: Received in formalin labeled \"{{PATIENT:{p.last}, {p.first}}}\" and \"left forearm\" is a 0.8 x 0.6 x 0.2 cm tan shave. "
                f"Inked blue, bisected, entirely submitted in cassette A1.\n\n"
                f"Findings discussed with {self.doctor()} on {self.date(d + timedelta(days=2))} at 10:15 by {{DOCTOR:{who.full}}}, MD.\n"
                f"Electronically signed out by {{DOCTOR:{who.full}}}, MD, {self.date(d + timedelta(days=2), False)}\n"
                f"Performed at {{HOSPITAL:{r.choice(_HOSPITALS)}}}, {self.address()}. CLIA {{LICENSE:{self.number(2)}D{self.number(7)}}}\n")

    def radiology(self) -> str:
        r, p, doc = self.r, self.person(), self.person()
        d = self.day()
        return (f"{r.choice(['MRI LUMBAR SPINE WITHOUT CONTRAST', 'CT ABDOMEN AND PELVIS WITH IV CONTRAST', 'XR KNEE 3 VIEWS RIGHT', 'MAMMOGRAM SCREENING BILATERAL'])}\n"
                f"Patient: {{PATIENT:{p.full}}}  DOB {self.dob()}\nOrder: {{ID:{self.number(9)}}}  Exam date: {self.date(d, False)} 08:41\nOrdering: {self.doctor()}\n\n"
                f"CLINICAL HISTORY: {r.randint(30, 88)} {r.choice(['yo', 'y/o', 'year old'])} {'female' if p.sex == 'F' else 'male'} with pain. History of {self.trap(_HISTORY)}.\n"
                f"COMPARISON: CT dated {self.date(d - timedelta(days=200))}; outside films from {{HOSPITAL:{r.choice(_HOSPITALS)}}}, ((2019)).\n"
                f"TECHNIQUE: [[Siemens]] 1.5T magnet. 100 mL [[Omnipaque]] 350.\n"
                f"FINDINGS: L4-5 disc bulge. {self.trap(_RAD_WORDS)}. 4 mm nodule, series 3 image 42. {self.trap(_RAD_WORDS)}.\n"
                f"IMPRESSION:\n1. {self.trap(_RAD_WORDS)}.\n2. Follow-up in 6-12 months per [[Fleischner]] criteria.\n\n"
                f"Critical result called to {self.doctor()} by {{DOCTOR:{doc.first[0]}. {doc.last}}} at 14:32 on {self.date(d)}.\n"
                f"Read by: {{DOCTOR:{doc.full}}}, {r.choice(_CREDENTIALS)}   Workstation {{IP:10.{r.randint(1, 250)}.{r.randint(1, 250)}.{r.randint(1, 250)}}}\n")

    def appeal(self) -> str:
        r, p, doc = self.r, self.person(), self.person()
        d = self.day()
        he, his = ("she", "her") if p.sex == "F" else ("he", "his")
        payer = r.choice(_PAYERS)
        return (f"{{HOSPITAL:{r.choice(_HOSPITALS)}}}\n{self.address()}\nTel {self.phone()} | Fax {self.phone('FAX')}\n\n{self.date(d, False)}\n\n"
                f"(({payer}))\nAttn: Appeals Department\n{{STREET:P.O. Box {r.randint(1000, 99999)}}}\n{self.town()}, (({r.choice(_STATES)})) {{ZIP:{r.randint(10000, 99399)}}}\n\n"
                f"RE: Appeal of denied services\nMember: {{PATIENT:{p.full}}}\nMember ID: {{HEALTH_PLAN:{r.choice(['W', 'XJB', 'ZGP'])}{self.number(9)}}}\n"
                f"Group: {{HEALTH_PLAN:{self.number(6)}}}\nClaim #: {{ID:{self.number(10)}}}\nReference: {{ID:A-{self.number(7)}}}\nDate of denial: {self.date(d - timedelta(days=20))}\n\n"
                f"To Whom It May Concern:\n\nI am writing on behalf of my patient, {{PATIENT:{p.full}}}, to appeal the denial of CPT [[27447]] ({self.trap(_DRUGS)}). "
                f"{p.title} {{PATIENT:{p.last}}} has [[{r.choice(_HISTORY)}]] and failed six months of conservative care. Since {self.date(d - timedelta(days=300))} {he} has been unable to work at {{ORGANIZATION:{r.choice(_EMPLOYERS)}}}. "
                f"Diagnosis codes [[M17.11]], [[M06.9]]. Per the [[American College of Rheumatology]] guideline ((2021)), this is standard of care.\n\n"
                f"{he.capitalize()} was seen by {self.doctor()} on {self.date(d - timedelta(days=60))}, who agrees with {his} plan. Please call me at {self.phone()} for a peer-to-peer review.\n\n"
                f"Sincerely,\n\n{{DOCTOR:{doc.full}}}, {r.choice(_CREDENTIALS)}\nNPI {{LICENSE:1{self.number(9)}}}\nEnclosures: office notes, [[MRI]] report\n")

    def prior_auth(self) -> str:
        r, p = self.r, self.person()
        doc = self.person()
        return (f"PRIOR AUTHORIZATION REQUEST FORM\nSection A - Member Information\nLast Name: {{PATIENT:{p.last}}}   First Name: {{PATIENT:{p.first}}}   MI: ((" + p.mi + "))\n"
                f"Date of Birth: {self.dob()}   Member ID #: {{HEALTH_PLAN:{r.choice(['H', 'MCD', ''])}{self.number(9)}}}\nAddress: {self.address()}\nPhone: {self.phone()}\n\n"
                f"Section B - Prescriber Information\nPrescriber Name: {{DOCTOR:{doc.full}}}, {r.choice(_CREDENTIALS)}   Specialty: [[Rheumatology]]\nNPI: {{LICENSE:1{self.number(9)}}}   DEA: {{LICENSE:B{doc.last[0].upper() if doc.last[0].isascii() else 'K'}{self.number(7)}}}\n"
                f"Office Contact: {{PERSON:{self.person().full}}}   Fax: {self.phone('FAX')}\n\n"
                f"Section C - Medication\nDrug Name: {self.trap(_DRUGS)}   Qty: 2 pens   Days Supply: 28\nDiagnosis: [[{r.choice(_HISTORY)}]]   ICD-10: [[K50.90]]\n"
                f"Previous therapies tried: {self.pick(_DRUGS, 2, '; ', True)}\nPA Reference No.: {{ID:PA{self.number(8)}}}\nNDC: [[0074-4339-02]]\n\n"
                f"Prescriber Signature: {{DOCTOR:{doc.full}}}   Date: {self.date(None, False)}\n")

    def portal_thread(self) -> str:
        r, p = self.r, self.person()
        n = self.person()
        d = self.day()
        return (f"From: {{PATIENT:{p.full}}}\nTo: {self.doctor()}\nSent: {self.date(d, False)} 9:14 PM\nSubject: question about my meds\n\n"
                f"hi dr {{DOCTOR:{n.last.lower()}}}, its {{PATIENT:{p.first}}}. i started the {self.trap(_DRUGS)} on {self.date(d - timedelta(days=9))} and my {r.choice(['hands', 'feet'])} still hurt. "
                f"my {r.choice(['husband', 'mom', 'daughter'])} {{PERSON:{self.person().first}}} thinks its the {self.trap(_HISTORY)}. can u call me at {self.phone()} or text my work cell {self.phone()}? "
                f"also we moved, new address is {self.address()}\nthx\n{{PATIENT:{p.first}}}\n\n"
                f"Reply from: {{DOCTOR:{n.full}}}, RN\n{self.date(d + timedelta(days=1), False)} 08:05\nHi {{PATIENT:{p.first}}},\nThanks for reaching out. {self.doctor()} would like you to come in "
                f"(({r.choice(['Thursday', 'Monday'])})) {self.date(d + timedelta(days=4))} at 2:30 pm. Please bring your pill bottles. Lab hours are 7-4 at our [[Radiology]] entrance.\n"
                f"Take care,\n{{DOCTOR:{n.first}}}\n")

    def phone_message(self) -> str:
        r, p = self.r, self.person()
        return (f"PHONE MESSAGE  {self.date()}  1440\nCaller: {self.relative(p, 'pt')}\nRe: {{PATIENT:{p.full}}}  DOB {self.dob()}\nCallback: {self.phone()} (cell) ok to leave VM\n"
                f"Msg: states pt fell {r.choice(['last night', 'on ' + self.date()])} at {{ORGANIZATION:{r.choice(_FACILITIES)}}}, hit head, on {self.trap(_DRUGS)}. Pharmacy is ((Walgreens)) on {{STREET:{r.choice(_STREETS)}}} in {self.town()}, "
                f"Rx # {{ID:{self.number(7)}}}.\nAdvised ED eval. {self.doctor()} notified. Taken by {self.nurse()}\n")

    def handoff(self) -> str:
        r = self.r
        rows = []
        for _ in range(3):
            p = self.person()
            rows.append(r.choice([
                f"Rm {r.randint(200, 599)}{r.choice(['A', 'B', ''])} {{PATIENT:{p.last}}} {r.randint(40, 88)}{p.sex} s/p [[{r.choice(_OPERATIONS)}]] POD{r.randint(1, 4)}. {self.pick(_VITALS, 2)}. [[JP]] drain 40 cc. Dr {{DOCTOR:{self.person().last}}} aware. "
                f"{self.relative(p, 'Pts')} at bedside. NPO p MN.",
                f"{r.randint(1, 20)}. {{PATIENT:{p.last}, {p.first[0]}.}} - {{AGE:{r.randint(90, 101)}}}yo {p.sex} DNR, fall risk, [[{r.choice(_SCORES)}]]. {self.pick(_LABS, 2)}. Gave {self.trap(_DRUGS)} at 0900. Needs [[Hoyer]] lift. D/c to {{ORGANIZATION:{r.choice(_FACILITIES)}}} {self.date()}.",
                f"Bed {r.randint(1, 40)}: Mr{'s' if p.sex == 'F' else ''}. {{PATIENT:{p.last}}}, adm {self.date()} w/ PNA. {self.trap(_SCORES)}, {self.trap(_SIGNS)}. ID (Dr. {{DOCTOR:{self.person().last}}}) following. Lives w/ {self.relative(p)}"]))
        return (f"SHIFT HANDOFF {r.choice(['7p-7a', '7a-7p'])} {self.date()}  Unit: [[4 West]]\n" + "\n".join(rows)
                + f"\nCharge: {{DOCTOR:{self.person().first}}} ((x{r.randint(2000, 9999)})). Report given to {self.nurse()} by {self.nurse()}\n")

    def dictation(self) -> str:
        """Dictated speech typed as heard: no commas, few stops, spoken numbers."""
        r, p = self.r, self.person()
        he = "she" if p.sex == "F" else "he"
        return (f"this is doctor {{DOCTOR:{self.person().full}}} dictating on {{PATIENT:{p.full}}} date of service {self.date(None, False)} medical record number {self.mrn()} "
                f"the patient is a {r.randint(30, 85)} year old {'woman' if p.sex == 'F' else 'man'} from {self.town()} who comes in today with {self.relative(p)} "
                f"{he} has a history of [[{r.choice(_HISTORY)}]] and was last seen by doctor {{DOCTOR:{self.person().last}}} at {{HOSPITAL:{r.choice(_HOSPITALS)}}} on {self.date()} "
                f"{he} takes {self.trap(_DRUGS)} and {self.trap(_DRUGS)} blood pressure 128 over 76 pulse 72 on exam {self.trap(_SIGNS)} "
                f"assessment and plan we will continue current medication {he} will call {{DOCTOR:{self.person().first}}} our nurse at {self.phone()} with any problems and follow up in three months end of dictation\n")

    def capitals(self) -> str:
        r, p, doc = self.r, self.person(), self.person()
        k = self.person()
        d = self.day()
        up = str.upper
        return (f"CONSULTATION\nPATIENT: {{PATIENT:{up(p.full)}}}\nDATE: {self.date(d, False)}\nREQUESTED BY: DR. {{DOCTOR:{up(doc.last)}}}\n"
                f"HISTORY: THIS IS A {r.randint(30, 88)}-YEAR-OLD {'FEMALE' if p.sex == 'F' else 'MALE'} WITH [[{up(r.choice(_HISTORY))}]] SEEN AT THE REQUEST OF DR. {{DOCTOR:{up(doc.full)}}}. "
                f"MR{'S' if p.sex == 'F' else ''}. {{PATIENT:{up(p.last)}}} LIVES IN {{CITY:{up(r.choice(_TOWNS))}}} WITH {'HER' if p.sex == 'F' else 'HIS'} {up(r.choice(_RELATION[k.sex]))} {{PERSON:{up(k.first)}}} AND WORKS AT {{ORGANIZATION:{up(r.choice(_EMPLOYERS))}}}. "
                f"PAIN BEGAN {{DATE:{_strftime(d - timedelta(days=40), '%B %-d').upper()}}}.\nMEDICATIONS: [[{up(r.choice(_DRUGS))}]], [[{up(r.choice(_DRUGS))}]].\n"
                f"EXAM: [[{up(r.choice(_SIGNS))}]]. [[ALERT AND ORIENTED]]. LUNGS CLEAR.\nIMPRESSION: [[DEGENERATIVE JOINT DISEASE]].\n"
                f"PLAN: [[PHYSICAL THERAPY]], RETURN IN 6 WEEKS. CALL {self.phone()}.\nTHANK YOU, DR. {{DOCTOR:{up(doc.last)}}}, FOR THIS REFERRAL.\n{{DOCTOR:{up(self.person().full)}}}, M.D.\n")

    def scanned(self) -> str:
        """A scanned letter as text recognition gives it: misread letters, lost spaces, broken lines."""
        r, p, doc = self.r, self.person(), self.person()

        def smudge(value: str) -> str:
            swaps = [("l", "1"), ("O", "0"), ("o", "0"), ("i", "1"), ("rn", "m"), ("S", "5"), ("e", "c")]
            r.shuffle(swaps)
            for a, b in swaps:
                i = value.find(a, 1)
                if i > 0:
                    return value[:i] + b + value[i + len(a):]
            return value
        wrapped = f"{p.first}\n{p.last}"
        return (f"{{HOSPITAL:{r.choice(_HOSPITALS)}}}\n{self.street()}\n{self.town()} , (({r.choice(_STATES)})) {{ZIP:{r.randint(10000, 99399)}}}\n\n"
                f"Dat e : {self.date(None, False)}\nRE : {{PATIENT:{smudge(p.first)} {smudge(p.last)}}}   D0B: {self.dob()}\nMRN : {self.mrn()}\n\n"
                f"Dear Dr . {{DOCTOR:{doc.last}}} ,\n\nThank you for refer ring this pleasant patient. As you know , {{PATIENT:{wrapped}}} has [[{r.choice(_HISTORY)}]] and was ad-\nmitted on {self.date()} . "
                f"The patient lives with {self.relative(p)}\nMedicat ions include {self.trap(_DRUGS)} . Exam : {self.trap(_SIGNS)} . I rec0mmend [[MRI]] of the lumbar\nspine .\n\n"
                f"Sincerely ,\n{{DOCTOR:{self.person().full}}} , M . D .\nPh0ne : {self.phone()}\n")

    def email_thread(self) -> str:
        r, p, a, b = self.r, self.person(), self.person(), self.person()

        def mail(x: _Person) -> str:
            plain = re.sub(r"[^a-z.]", "", f"{x.first}.{x.last}".lower())
            return "{EMAIL:" + (plain or "a.b") + f"@{r.choice(['eastmoorhealth.org', 'mercyridge.example', 'gmail.com'])}" + "}"
        d = self.day()
        return (f"From: {{DOCTOR:{a.last}, {a.first}}} <{mail(a)}>\nSent: {self.date(d, False)} 4:52 PM\nTo: {{DOCTOR:{b.full}}} <{mail(b)}>\nCc: {{DOCTOR:{self.person().full}}}\nSubject: RE: {{PATIENT:{p.last}}} transfer\n\n"
                f"{{DOCTOR:{b.first}}},\n\nBed is ready for {{PATIENT:{p.full}}} (MRN {self.mrn()}). {r.choice(['EMS', 'Transport'])} ETA 1800. {{PATIENT:{p.first}}}'s {r.choice(['son', 'daughter'])} {{PERSON:{self.person().first}}} has the paperwork. "
                f"Please make sure [[Infectious Disease]] sees the patient for the [[Hickman]] line.\n\nThanks,\n{{DOCTOR:{a.first}}}\n\n{{DOCTOR:{a.full}}}, MSN, RN | [[Case Management]]\n{{HOSPITAL:{r.choice(_HOSPITALS)}}} | {self.phone()} | pager {self.phone()}\n\n"
                f"> On {self.date(d, False)}, {{DOCTOR:{b.full}}} wrote:\n> Any update on {{PATIENT:{p.last}}}? {self.doctor()} wants to round by 5. Family is driving from {self.town()}.\n> - (({b.first[0]}.))\n")

    def table(self) -> str:
        r = self.r
        sep = r.choice(["\t", " | ", "   "])
        rows = [["Patient", "DOB", "MRN", "Provider", "Appt", "Reason"]]
        for _ in range(4):
            p, q = self.person(), self.person()
            rows.append([r.choice([f"{{PATIENT:{p.last}, {p.first}}}", f"{{PATIENT:{p.full}}}"]), self.dob(), self.mrn(),
                         f"{{DOCTOR:{q.last}}}", self.date(None, False), f"[[{r.choice(_HISTORY)}]]"])
        meds = [["Medication", "Dose", "Route", "Started", "Prescriber"]]
        for _ in range(3):
            meds.append([f"[[{r.choice(_DRUGS).split()[0]}]]", f"{r.choice([5, 10, 20, 40])} mg", "PO daily", self.date(), f"{{DOCTOR:{self.person().last}}}"])
        labs = [["Test", "Result", "Ref Range", "Flag"], ["[[Hemoglobin]]", "11.8", "12.0-15.5", "L"], ["[[Potassium]]", "4.1", "3.5-5.1", ""], ["[[Sed Rate]]", "44", "0-20", "H"]]
        return ("CLINIC SCHEDULE " + self.date() + "\n" + "\n".join(sep.join(x) for x in rows) + "\n\nMEDICATION LIST\n"
                + "\n".join(sep.join(x) for x in meds) + "\n\n" + "\n".join(sep.join(x) for x in labs) + "\n")

    def canadian(self) -> str:
        r, p, doc = self.r, self.person(), self.person()
        town, prov = r.choice(_TOWNS_CA)
        letters = "ABCEGHJKLMNPRSTVXY"
        postal = f"{r.choice(letters)}{r.randint(1, 9)}{r.choice(letters)}{r.choice([' ', ' ', ''])}{r.randint(1, 9)}{r.choice(letters)}{r.randint(1, 9)}"
        plain = re.sub(r"[^A-Z]", "", p.last.upper())[:3].ljust(3, "X") + (p.first[0].upper() if p.first[0].isascii() else "E")
        card = {"ON": f"OHIP #: {{HEALTH_PLAN:{self.number(4)}-{self.number(3)}-{self.number(3)}-{r.choice(letters)}{r.choice(letters)}}}",
                "QC": f"RAMQ: {{HEALTH_PLAN:{plain} {self.number(4)} {self.number(4)}}}",
                "BC": f"PHN: {{HEALTH_PLAN:9{self.number(3)} {self.number(3)} {self.number(3)}}}",
                "AB": f"AHC PHN {{HEALTH_PLAN:{self.number(5)}-{self.number(4)}}}"}.get(prov, f"Health Card No. {{HEALTH_PLAN:{self.number(9)}}}")
        when = self.day()
        iso = "{DATE:" + r.choice([when.isoformat(), _strftime(when, "%d/%m/%Y"), _strftime(when, "%-d %B %Y"), f"{when.day} {when.strftime('%b')} {when.year}"]) + "}"
        return (f"REFERRAL FORM\nPatient: {{PATIENT:{p.full}}}   DOB (yyyy-mm-dd): {self.dob()}\n{card}\nAddress: {self.street()}, {{CITY:{town}}}, (({prov})) {{LOCATION:{postal}}}\nHome: {self.phone()}  SIN: {{SSN:{self.number(3)} {self.number(3)} {self.number(3)}}}\n\n"
                f"Date of referral: {iso}\nTo: Dr. {{DOCTOR:{doc.full}}}, [[Rheumatology]], {{HOSPITAL:{r.choice(['Sunnybrook', 'Hôpital Sainte-Justine', 'Kelowna General Hospital', 'Lakeridge Health'])}}}\n\n"
                f"Dear {{DOCTOR:{doc.first}}},\n\nThank you for seeing this {r.randint(30, 80)} year old {r.choice(['teacher', 'millwright', 'nurse'])} with query [[{r.choice(_HISTORY)}]]. ESR 44 mm/h, creatinine 88 µmol/L, HbA1c 0.071. "
                f"{p.title[:-1]} {{PATIENT:{p.last}}} recently moved from {{CITY:{r.choice(_TOWNS_CA)[0]}}}, (({r.choice(['Ontario', 'Alberta', 'Nova Scotia'])})), and works for {{ORGANIZATION:{r.choice(['Tim Hortons', 'Hydro One', 'Durham District School Board', 'Teck Resources'])}}}.\n\n"
                f"Sincerely,\nDr. {{DOCTOR:{self.person().full}}}, MD CCFP\nCPSO# {{LICENSE:{self.number(5)}}}  Billing # {{LICENSE:{self.number(6)}}}\n")

    def emergency(self) -> str:
        r, p = self.r, self.person()
        he, his = ("She", "her") if p.sex == "F" else ("He", "his")
        d = self.day()
        age = r.randint(24, 89)
        return (f"EMERGENCY DEPARTMENT NOTE\nArrival: {self.date(d, False)} 22:47 via EMS\n\nHPI: {{PATIENT:{p.full}}} is a {age} y.o. {'female' if p.sex == 'F' else 'male'} with PMH of [[{r.choice(_HISTORY)}]], {self.trap(_HISTORY)}, and HTN who presents after a fall at {{ORGANIZATION:{r.choice(_EMPLOYERS)}}}. "
                f"Per {self.relative(p)} {he.lower()} was found down at 9 pm. {he} was discharged from {{HOSPITAL:{r.choice(_HOSPITALS)}}} on {self.date(d - timedelta(days=12))}.\n\n"
                f"Social History: {he} lives in {self.town()} (({r.choice(_STATE_NAMES)})), {{LOCATION:{r.choice(_COUNTIES)}}}. Retired from {{ORGANIZATION:{r.choice(_EMPLOYERS)}}} in ((2011)). Quit smoking in ((1998)). Drinks 2-3 beers/week. Attends {{ORGANIZATION:{r.choice(['St. Casimir Parish', 'Mount Zion AME Church', 'Temple Beth Shalom'])}}}.\n"
                f"Family History: Mother died at {{AGE:{r.randint(90, 99)}}} of [[Alzheimer's]]; father with MI at 61.\nAllergies: [[Penicillin]], [[Sulfa]], [[Keflex]]\n\n"
                f"Exam: {self.pick(_VITALS, 3)}. {self.trap(_SIGNS)}. {self.trap(_SIGNS)}. {self.trap(_SCORES)}.\nED Course: {self.pick(_LABS, 3)}. {self.trap(_DRUGS)} given at 2315. [[Ortho]] consulted, d/w {self.doctor()}. "
                f"Pt signed out to {self.doctor()} at 0700 pending CT.\n\nDispo: Admit to [[Medicine]]. Tetanus updated, lot [[U5823AA]].\nScribe: {{PERSON:{self.person().full}}}\n")

    def social_work(self) -> str:
        r, p = self.r, self.person()
        he, his, him = ("She", "her", "her") if p.sex == "F" else ("He", "his", "him")
        k = self.person()
        return (f"PSYCHOSOCIAL ASSESSMENT\nDate: {self.date(None, False)}\nClient: {{PATIENT:{p.first} {p.last}}}\n\n{{PATIENT:{p.first}}} was referred by {self.doctor()}. {he} grew up in {self.town()} and moved to {self.town()} with {self.relative(p)} in ((2014)). "
                f"{he} has been separated from {{PERSON:{k.full}}} since {self.date()}. {{PERSON:{k.first}}} has custody of the children, {{PERSON:{self.person().first}}} (7) and {{PERSON:{self.person().first}}} (4), who attend {{ORGANIZATION:{r.choice(['Pine Bluff Elementary', 'St. Agnes School', 'Lincoln Middle School'])}}}. "
                f"{{PATIENT:{p.first}}} says {his} boss at {{ORGANIZATION:{r.choice(_EMPLOYERS)}}} is supportive. Probation officer {{PERSON:{self.person().full}}}, {{LOCATION:{r.choice(_COUNTIES)}}}, {self.phone()}. Case No. {{ID:{r.randint(18, 26)}-CR-{self.number(5)}}}.\n"
                f"Screening: {self.trap(_SCORES)}; denies SI. Sober since {self.date()}; attends [[AA]] and has a sponsor, {{PERSON:{self.person().first} {r.choice('BKLMW')}.}}\n"
                f"Plan: {{PATIENT:{p.first}}} will call [[Medicaid]] about transport. Emergency contact is {self.relative(p)} at {self.phone()}. Email {{EMAIL:{r.choice(['sunny', 'lil', 'big'])}{r.choice(['mama', 'bear', 'dog'])}{r.randint(10, 99)}@yahoo.com}}.\n"
                f"{{DOCTOR:{self.person().full}}}, {r.choice(_ALLIED)}\nLic. # {{LICENSE:SW{self.number(5)}}}\n")

    def obstetric(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        baby = r.choice(["Baby Boy", "Baby Girl", "BB", "BG"])
        return (f"LABOR & DELIVERY SUMMARY\n{{PATIENT:{p.full}}}, G[[3]]P[[2]]002, EDD {self.date(d + timedelta(days=5))} by LMP {self.date(d - timedelta(days=275))}, GBS neg, [[Rh]] positive.\n"
                f"Presented {self.date(d)} at 0315 in labor. [[Bishop]] score 8. [[Pitocin]] started. FHT category I. SVD of viable infant at 14:07 by {self.doctor()}, assisted by CNM {{DOCTOR:{self.person().full}}}. "
                f"[[Apgar]] 8/9, weight 3420 g. Father of baby {{PERSON:{self.person().full}}} present.\nInfant: {baby} {{PATIENT:{p.last}}}, MRN {self.mrn()}, band {{ID:{self.number(6)}}}. Named {{PERSON:{self.person().first}}} at discharge. [[Hep B]] vaccine lot [[7KR32]]. Ballard 39 wks.\n"
                f"Pediatrician: {self.doctor()}. PPD 1 fundus firm, [[Homans]] neg. Lactation: {self.nurse()}. D/c {self.date(d + timedelta(days=2))}.\n")

    def oncology(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        return (f"ONCOLOGY FOLLOW-UP\nName: {{PATIENT:{p.full}}}\nReferring MD: {self.doctor()}\n\nOncologic History:\n- {self.date(d - timedelta(days=700))}: core biopsy, IDC, ER+/PR+, HER2 neg, [[Nottingham]] grade 2\n"
                f"- {self.date(d - timedelta(days=640))}: lumpectomy with Dr. {{DOCTOR:{self.person().last}}} at {{HOSPITAL:{r.choice(_HOSPITALS)}}}, pT1cN0\n- {self.date(d - timedelta(days=560))} to {self.date(d - timedelta(days=500))}: [[Taxol]] weekly x12, [[Herceptin]]\n"
                f"- ((2024)): [[Oncotype]] 14\n\nInterval: {p.title} {{PATIENT:{p.last}}} feels well. Tolerating [[Arimidex]]. [[Neulasta]] stopped. Port-a-Cath flushed. {self.trap(_SCORES)}. {self.pick(_LABS, 3)}, CA 27.29 [[22]].\n"
                f"Trial: consented to [[KEYNOTE-756]], subject ID {{ID:{self.number(3)}-{self.number(4)}}}, by {{DOCTOR:{self.person().full}}} (research coordinator).\n"
                f"Assessment: Stage IA, NED. Discussed with {self.relative(p)} who drove from {self.town()}.\nRTC {self.date(d + timedelta(days=90))}. Next mammogram {self.date(d + timedelta(days=120))}.\n")

    def instructions(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        rows = "\n".join(f"  (({r.choice(['Mon', 'Tue', 'Wed', 'Thu', 'Fri'])})) {self.date(d + timedelta(days=7 * i))} at {r.randint(8, 11)}:{r.choice(['00', '15', '30'])} AM - {self.doctor()}, [[{r.choice(_DEPTS)}]], ((Suite {r.randint(100, 900)}))" for i in range(1, 4))
        return (f"AFTER VISIT SUMMARY for {{PATIENT:{p.full}}}\n\nYou were seen by {self.doctor()} on {self.date(d, False)}.\n\nUpcoming appointments:\n{rows}\n\nMedicines:\n- START {self.trap(_DRUGS)}\n- STOP {self.trap(_DRUGS)}\n\n"
                f"[[Call 911]] for chest pain. Questions? Call [[Patient Relations]] at {self.phone()} or visit {{URL:www.{r.choice(['eastmoorhealth', 'mercyridge'])}.org/mychart}}.\nMyChart user name: {{USERNAME:{p.first[0].lower() if p.first[0].isascii() else 'e'}{re.sub(r'[^a-z]', '', p.last.lower())}{r.randint(10, 99)}}}\n"
                f"Your care team: {{DOCTOR:{self.person().first}}} (nurse), {{DOCTOR:{self.person().first}}} (pharmacist)\n")

    def workers_comp(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        return (f"PHYSICAL THERAPY INITIAL EVALUATION\nPt Name: {{PATIENT:{p.full}}}   DOI: {self.date(d - timedelta(days=30), False)}   Visit #: 1 of 12\nEmployer: {{ORGANIZATION:{r.choice(_EMPLOYERS)}}}   Occupation: forklift operator\n"
                f"WC Claim: {{ID:WC{self.number(8)}}}   Adjuster: {{PERSON:{self.person().full}}} {self.phone()} ext. (({r.randint(100, 999)}))\nReferring: {self.doctor()}\n\n"
                f"S: Pt reports slipping on ice {self.date(d - timedelta(days=30))} while unloading at {{ORGANIZATION:{r.choice(_EMPLOYERS)}}} in {self.town()}. Pain [[7/10]]. Goal: return to coaching (({r.choice(['Little League', 'soccer'])})).\n"
                f"O: ROM L shoulder flex 110, MMT [[4/5]]. [[Neer]] and [[Hawkins-Kennedy]] positive, [[Speed's]] neg. TUG 11.2 s. [[Berg]] 48/56. [[Theraband]] red.\nA: Impingement, L. DASH 44.\nP: 2x/wk x 6 wks. HEP issued.\n"
                f"{{DOCTOR:{self.person().full}}}, {r.choice(_ALLIED[:2])}  License {{LICENSE:PT{self.number(5)}}}\n")

    def work_excuse(self) -> str:
        r, p = self.r, self.person()
        d = self.day()
        his = "her" if p.sex == "F" else "his"
        return (f"{{HOSPITAL:{r.choice(_HOSPITALS)}}}\n{self.address()}\n\n{self.date(d, False)}\n\nRe: {{PATIENT:{p.full}}}\n\nTo Whom It May Concern,\n\n{{PATIENT:{p.full}}} was under my care from {self.date(d - timedelta(days=5))} through {self.date(d)}. "
                f"Please excuse {his} absence from {{ORGANIZATION:{r.choice(_EMPLOYERS)}}}. {p.title} {{PATIENT:{p.last}}} may return on {self.date(d + timedelta(days=3))} with no lifting over 20 lbs. "
                f"If you have questions please contact {{PERSON:{self.person().first}}} at my office, {self.phone()}.\n\nSincerely,\n{{DOCTOR:{self.person().full}}}, {r.choice(_CREDENTIALS)}\n")

    def long_term_care(self) -> str:
        r, p = self.r, self.person()
        return (f"HOME HEALTH / LTC NOTE {self.date(None, False)}\nResident {{PATIENT:{p.full}}}, {{AGE:{r.randint(90, 104)}}} years old, Rm {r.randint(1, 99)}, {{ORGANIZATION:{r.choice(_FACILITIES)}}}, {self.town()}.\n"
                f"Dx: [[Lewy body dementia]], CHF. {self.trap(_SCORES)}. Turns {{AGE:{r.randint(91, 105)}}} on {self.date()}. POA is {self.relative(p)} ph {self.phone()}. Medicare # {{HEALTH_PLAN:{r.randint(1, 9)}EG{r.randint(1, 9)}-TE{r.randint(1, 9)}-MK{r.randint(10, 99)}}}. SSN {{SSN:{r.randint(100, 665)}-{r.randint(10, 99)}-{r.randint(1000, 9999)}}}.\n"
                f"Wound: stage 2 sacrum 2 x 1.5 cm, [[Mepilex]] applied. [[Unna]] boot R leg. {self.trap(_DRUGS)} held. Fall on {self.date()} witnessed by aide {{PERSON:{self.person().first}}}.\n"
                f"Hospice referral to {{ORGANIZATION:Gentle Path Hospice}}; chaplain {{PERSON:{self.person().full}}} visits weekly. Veteran, served in ((Korea)). Born in {self.town()}.\n{self.nurse()}\n")

    def device_clinic(self) -> str:
        r, p = self.r, self.person()
        return (f"DEVICE CLINIC - REMOTE CHECK\nPt: {{PATIENT:{p.last}, {p.first}}}  DOB {self.dob()}\nGenerator: [[Medtronic]] Azure XT DR MRI, model [[W1DR01]], S/N {{DEVICE:RNB{self.number(6)}H}}, implanted {self.date()} by {self.doctor()}\n"
                f"RA lead: [[Abbott]] Tendril, serial number {{DEVICE:CAU{self.number(6)}}}. RV lead SN {{DEVICE:PJN{self.number(7)}}}.\nBattery 8.2 yrs. AP 34% VP 1.2%. AF burden <1%. Threshold 0.75 V @ 0.4 ms. Mode [[DDDR]] 60-130.\n"
                f"CPAP: [[ResMed]] AirSense 10, serial {{DEVICE:{self.number(11)}}}. Monitor MAC {{DEVICE:{':'.join(f'{r.randint(0, 255):02X}' for _ in range(6))}}}.\nMessage left for {self.relative(p)} at {self.phone()}. Next remote {self.date()}.\nReviewed by {{DOCTOR:{self.person().full}}}, RN, CCDS\n")

    def immunization(self) -> str:
        r, p = self.r, self.person()
        rows = "\n".join(f"{self.date(None, False)}  {v}  lot [[{lot}]]  L deltoid  given by {{DOCTOR:{self.person().first[0]}. {self.person().last}}}" for v, lot in
                         r.sample([("[[Tdap (Boostrix)]]", "4X7MB"), ("[[Pfizer]] COVID-19", "EW0182"), ("[[Moderna]]", "039K20A"), ("[[Shingrix]]", "9N3YT"), ("Flu, [[Fluzone]] HD", "UT7681BA"), ("[[Prevnar 20]]", "FM7431")], 3))
        return (f"IMMUNIZATION RECORD\nName: {{PATIENT:{p.full}}}  Birthdate: {self.dob()}\nParent/Guardian: {{PERSON:{self.person().first} {p.last}}}\nSchool: {{ORGANIZATION:{r.choice(['Bluebonnet Elementary School', 'Roosevelt High', 'St. Agnes School'])}}}\n\n{rows}\n\nRecord verified by {self.nurse()}, {{ORGANIZATION:{r.choice(_COUNTIES)} Health Department}}\n")

    def pharmacy_call(self) -> str:
        r, p = self.r, self.person()
        return (f"RX CLARIFICATION {self.date()}\n{{PERSON:{self.person().first}}} from ((CVS)) #((4821)) in {self.town()} called re {{PATIENT:{p.full}}}, dob {self.dob()}. Rx {{ID:{self.number(7)}}} for {self.trap(_DRUGS)} written by {self.doctor()} {self.date()} - sig unclear. "
                f"Insurance rejects, needs PA (BIN ((610014)), PCN ((MEDDPRIME)), ID {{HEALTH_PLAN:{self.number(9)}}}). Verbal order given: {self.trap(_DRUGS)}, #30, RF x2. Read back. Spoke w/ RPh {{PERSON:{self.person().full}}}. DEA {{LICENSE:F{r.choice('ABGKRST')}{self.number(7)}}}.\n- {self.nurse()}\n")

    KINDS = ("operative", "pathology", "radiology", "appeal", "prior_auth", "portal_thread", "phone_message", "handoff", "dictation",
             "capitals", "scanned", "email_thread", "table", "canadian", "emergency", "social_work", "obstetric", "oncology",
             "instructions", "workers_comp", "work_excuse", "long_term_care", "device_clinic", "immunization", "pharmacy_call")

    def generate(self, n: int) -> list[TrickyCase]:
        """`n` notes, the kinds in turn; `family` of each is its kind."""
        out = []
        for i in range(n):
            kind = self.KINDS[i % len(self.KINDS)]
            out.append(parse(f"dev-{kind}-{i:04d}", kind, getattr(self, kind)()))
        return out


# -- names that are ordinary words (D-49) -----------------------------------------------------------------
_WORD_GIVEN = ("Will May June April Grace Hope Faith Joy Mark Bill Pat Sue Frank Rich Drew Chase Miles Grant Art Gene Ray Dawn "
               "Rose Iris Ivy Lily Holly Amber Summer Penny Jack Max Olive Violet Ruby Heather Dean Glen Carol Hunter").split()
_WORD_SURNAMES = "Walker Turner Good Early Case Price Best Young Stone Bell Banks Fields".split()
_PLAIN_SURNAMES = "Vandermeer Okafor Castellano Whitcombe Nakashima Lindqvist".split()
_WORD_CONTEXTS = [
    "Patient: {PATIENT:%F %L}\nSeen today.", "patient name: {PATIENT:%f %l}", "NAME: {PATIENT:%FU %LU}", "Emergency contact: {PERSON:%F %L}",
    "{PATIENT:%F %L} returned today.", "{PATIENT:%F} reports less pain.", "Reviewed labs. {PATIENT:%F} said the swelling is better.",
    "{PATIENT:%FU} REPORTS LESS PAIN TODAY.", "Spoke with {PERSON:%F} about the plan.", "Told {PATIENT:%F} to bring the list.",
    "{PATIENT:%F}'s mother called.", "Her daughter {PERSON:%F} drove.", "Seen by Dr. {DOCTOR:%L} today.", "Mr. {PATIENT:%L} is doing well.",
    "SPOKE WITH {PERSON:%FU %LU} ABOUT MEDS.", "Nurse: {DOCTOR:%f}", "Interpreter {PERSON:%F %L} present.", "{DOCTOR:%F %L}, RN",
    "Signed by: {DOCTOR:%F %L}, MD", "{PATIENT:%F %L} is a 61 yo with gout.", "Called {PERSON:%F} at home; no answer.",
    "Referred by {DOCTOR:%F %L}.", "Accompanied by {PERSON:%F %L}.", "pt {PATIENT:%f %l} seen today", "{PATIENT:%F %L} seen. {PATIENT:%L} agrees.",
]
_WORD_USES = """Will follow up in 2 weeks.|PT WILL CALL WITH RESULTS.|May need MRI if no improvement.|Drew blood cultures x2.|
Mark tender joints on the diagram.|Bill to Medicare Part B.|Hope to wean off oxygen.|Iris: round, reactive.|Case manager to call.|
MAX ASSIST FOR TRANSFERS.|WALKER AT BEDSIDE.|Faith-based support group recommended.|Chase pathology results tomorrow.|
Don gloves and gown before entry.|Ward round at 0900.|Rocky course after surgery.|Gene panel sent for BRCA1/2.|Rose spots on trunk.|
Crystal arthropathy suspected.|HOPE AND FAITH DISCUSSED WITH CHAPLAIN.|Ambulates with a walker.|Phlebotomy drew labs at 0800.|
Living will and advance directive on file.|GRACE score 112.|Hunter criteria met.|Fisher grade 3 SAH.|Olive oil for cerumen.|
Grant application pending.|Violet papules on wrists.|Ruby lesions, likely cherry angiomas.|Amber urine.|Best corrected acuity 20/25.|
Early satiety, no emesis.|Good air entry bilaterally.|Stone passed overnight.|Price of insulin is a barrier.|Young adult onset.|
Frank hematuria.|Pat dry, apply barrier cream.|Rich in potassium.|Dawn phenomenon, adjust basal.|Art therapy weekly.|
Joy and interest reduced.|Bell curve explained.|Fields cut on the left.|Turner syndrome mosaic.|Penny-sized ulcer.|
Summer cold, resolving.|Ray amputation of the 5th toe.|Rich vascular supply.|Heather-mixture stockings fit well.|Max dose reached.|
Glen plaid pattern keratopathy.|Miles walked per day: 2.|Jack-knife position.|Holly berries ingested.|Lily pad sign on CT.|
Ivy exposure, rash.|Dean of students notified.|Carol singing group.|Case discussed at tumor board.|Banks of the sulcus effaced.""".replace("\n", "").split("|")


def word_name_cases(seed: int = 0) -> list[TrickyCase]:
    """Each given name with a plain and a word surname in every person context, and the word uses."""
    r, out = random.Random(f"word-{seed}"), []
    for first in _WORD_GIVEN:
        for last in (r.choice(_PLAIN_SURNAMES), r.choice(_WORD_SURNAMES)):
            for context in _WORD_CONTEXTS:
                text = context
                for mark, value in (("%FU", first.upper()), ("%LU", last.upper()), ("%F", first), ("%L", last), ("%f", first.lower()), ("%l", last.lower())):
                    text = text.replace(mark, value)
                out.append(parse(f"word-{len(out):05d}", "people", text))
    for use in _WORD_USES:
        out.append(parse(f"word-{len(out):05d}", "words", f"[[{use}]]"))
    return out
