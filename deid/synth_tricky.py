"""Tricky-case set: hand-written edge cases with gold answers, scored by family (precision, recall, F1).

Every case is invented. Inline marks give the answer:

    {TYPE:text}   an identifier that must be replaced (TYPE as in deid/synth.py: PATIENT, DATE, ...)
    [[text]]      a trap: looks like an identifier but is not, and must stay exactly as written
    ((text))      neutral: not scored either way (states, standalone years, times of day)

Families cover names that are also ordinary words (Will, Hope, May, Mark...) in every casing,
eponyms (Parkinson's, Murphy's sign), clinical numbers that look like dates or IDs (BP 120/80,
5/5 strength, ICD-10 codes), dates and ages in many forms, contact details, ID numbers, places
whose names are words (Normal, Reading, Mobile), relatives, broken and OCR-damaged text, names
from many languages, form labels and signatures.

Family "known_limits" holds cases no rule or model here resolves; the release gate excludes it.

    python -m deid.cli tricky                   # rules only
    DEID_MODELS_DIR=models python -m deid.cli tricky --engines rules,gliner2 --verify openmed
"""

from __future__ import annotations

import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from .evaluate import scored_span
from .synth import Note

_MARK = re.compile(r"\{([A-Z_]+):(.*?)\}|\[\[(.*?)\]\]|\(\((.*?)\)\)", re.S)


@dataclass
class TrickyCase:
    family: str
    note: Note
    traps: list[tuple[int, int]] = field(default_factory=list)


def parse(case_id: str, family: str, marked: str) -> TrickyCase:
    """Turn a marked-up line into plain text with gold spans, traps and neutral spans."""
    out, gold, traps, ignore, pos = [], [], [], [], 0
    length = 0
    for m in _MARK.finditer(marked):
        out.append(marked[pos:m.start()])
        length += m.start() - pos
        if m.group(1):
            value, kind = m.group(2), m.group(1)
        else:
            value, kind = (m.group(3), "TRAP") if m.group(3) is not None else (m.group(4), "IGNORE")
        start, end = length, length + len(value)
        out.append(value)
        length = end
        if kind == "TRAP":
            traps.append((start, end))
        elif kind == "IGNORE":
            ignore.append((start, end))
        else:
            gold.append((start, end, kind))
        pos = m.end()
    out.append(marked[pos:])
    return TrickyCase(family, Note(case_id, "".join(out), gold, ignore), traps)


# -- names that are ordinary words, in name and word positions --------------------------------------
# (first name, surname, sentences where the word is not a name)
WORD_NAMES: list[tuple[str, str, list[str]]] = [
    ("Will", "Turner", ["Patient [[will]] return in two weeks.", "[[Will]] start metformin tomorrow.",
                        "Has a living [[will]] on file.", "Today, I, [[wIll]] take a break from the gym.",
                        "Strong [[will]] to recover."]),
    ("Hope", "Alvarez", ["We [[hope]] the rash clears.", "[[Hope]] is that the swelling resolves.",
                         "Lost [[hope]] after the diagnosis."]),
    ("Faith", "Okafor", ["Patient has strong religious [[faith]].", "[[Faith]]-based counseling offered."]),
    ("Grace", "Lindqvist", ["Moves with [[grace]] despite the knee.", "[[Grace]] period for refills ends Friday."]),
    ("Joy", "Patel", ["Reports [[joy]] in gardening again.", "[[Joy]] and appetite improved."]),
    ("Mark", "Feldman", ["Skin [[mark]] noted on left forearm.", "[[Mark]] the incision site.",
                         "Birth [[mark]] unchanged."]),
    ("Bill", "Hughes", ["Questions about the hospital [[bill]].", "[[Bill]] the insurance for the visit."]),
    ("Rose", "Kaminski", ["Blood pressure [[rose]] after exertion.", "Temperature [[rose]] overnight.",
                          "[[Rose]] spots on the abdomen."]),
    ("Iris", "Moreau", ["Pupil and [[iris]] normal.", "[[Iris]] coloboma, right eye."]),
    ("Ivy", "Brennan", ["Rash after poison [[ivy]] exposure.", "[[Ivy]] dermatitis on both forearms."]),
    ("May", "Chen", ["Patient [[may]] shower tomorrow.", "[[May]] need a repeat CT.", "Symptoms [[may]] worsen."]),
    ("June", "Abernathy", ["Follow-up planned for early ((June)).", "Vaccinated in late ((June))."]),
    ("April", "Novak", ["Last seen in ((April)).", "Plan to taper by ((April))."]),
    ("August", "Lindgren", ["An [[august]] panel of specialists reviewed it."]),
    ("Frank", "Mbeki", ["[[Frank]] blood in the stool.", "Had a [[frank]] discussion about prognosis."]),
    ("Pat", "Robbins", ["[[Pat]] dry after bathing.", "Instructed to [[pat]] the wound dry."]),
    ("Sue", "Whitfield", ["Family may [[sue]] the facility, per social work."]),
    ("Rich", "Delacroix", ["Diet [[rich]] in fiber.", "[[Rich]] in potassium, so limit bananas."]),
    ("Dean", "Ostrowski", ["Letter sent to the medical school [[dean]]."]),
    ("Hunter", "Blake", ["Works as a deer [[hunter]] in the fall."]),
    ("Chase", "Morgan", ["Do not [[chase]] the potassium overnight."]),
    ("Miles", "Davenport", ["Walks two [[miles]] a day.", "[[Miles]] walked per week: 10."]),
    ("Grant", "Ferreira", ["Applied for a research [[grant]].", "[[Grant]] access to the portal."]),
    ("Drew", "Castillo", ["Phlebotomy [[drew]] four tubes.", "Nurse [[drew]] blood at 08:00."]),
    ("Ray", "Kowalczyk", ["X-[[ray]] of the chest was clear.", "[[Ray]] of light visible on the scan edge."]),
    ("Art", "Simmons", ["Enjoys [[art]] therapy on Tuesdays.", "[[Art]] class helps her mood."]),
    ("Max", "Hoffmann", ["[[Max]] dose 4 g per day.", "Pain at [[max]] was 9/10."]),
    ("Don", "Rinaldi", ["[[Don]] gloves before the dressing change."]),
    ("Carol", "Whitaker", ["Sang a Christmas [[carol]] at the group session."]),
    ("Penny", "Lawson", ["Lesion the size of a [[penny]]."]),
    ("Sandy", "Brooks", ["[[Sandy]] stool reported.", "Gritty, [[sandy]] feeling in both eyes."]),
    ("Dawn", "Peterson", ["Wakes at [[dawn]] with chest tightness."]),
    ("Eve", "Rasmussen", ["Anxious on the [[eve]] of surgery.", "Symptoms began on ((New Year's Eve))."]),
    ("Summer", "Hayes", ["Worse in the [[summer]] heat.", "[[Summer]] allergies flaring."]),
    ("Holly", "Gardner", ["Allergic to [[holly]] berries."]),
    ("Amber", "Quinn", ["[[Amber]] colored urine.", "Urine [[amber]], clear."]),
    ("Crystal", "Vance", ["Uric acid [[crystal]] seen on aspiration.", "[[Crystal]] arthropathy suspected."]),
    ("Heather", "Nakamura", ["Rash after walking through [[heather]]."]),
    ("Ginger", "McAllister", ["Takes [[ginger]] tea for nausea.", "[[Ginger]] chews help the nausea."]),
    ("Cliff", "Harrington", ["Fell from a [[cliff]] while hiking in ((2019))."]),
    ("Glen", "Ashworth", ["Lives in a [[glen]] far from town."]),
    ("Brook", "Sorensen", ["Will not [[brook]] any delay in surgery, per family."]),
    ("Gene", "Albright", ["BRCA1 [[gene]] testing negative.", "[[Gene]] panel sent to the lab."]),
    ("Jack", "Doyle", ["Uses a [[jack]] to lift the car at work."]),
    ("Bob", "Lindstrom", ["Hair cut in a [[bob]]."]),
    ("Guy", "Lemieux", ["Says the other [[guy]] at work was sick too."]),
    ("Young", "Park", ["Looks [[young]] for her age.", "[[Young]] adults are at higher risk."]),
    ("Price", "Whitman", ["Concerned about the [[price]] of insulin."]),
    ("King", "Oduya", ["Ate [[king]] crab, then hives."]),
    ("Walker", "Bryant", ["Uses a [[walker]] at home.", "[[Walker]] with tennis balls recommended."]),
    ("Baker", "Holt", ["Works as a [[baker]], up at 3 am."]),
    ("Cook", "Mendez", ["Unable to [[cook]] since the stroke."]),
    ("Stone", "Galloway", ["Kidney [[stone]] passed.", "[[Stone]] analysis: calcium oxalate."]),
    ("Banks", "Okonkwo", ["River [[banks]] flooded near the clinic."]),
    ("Wells", "Fairbanks", ["[[Wells]] score 1.5, low probability of PE."]),
    ("Brown", "Iyer", ["[[Brown]] discharge from the left ear."]),
    ("White", "Sandoval", ["[[White]] count 11.2.", "Tongue coated [[white]]."]),
    ("Green", "Adeyemi", ["[[Green]] sputum for three days."]),
    ("Black", "Thornton", ["[[Black]] tarry stools since ((Monday))."]),
]


def _word_name_cases() -> list[tuple[str, str]]:
    cases = []
    for first, last, words in WORD_NAMES:
        cases += [
            ("word_names", f"Patient: {{PATIENT:{first} {last}}}\nSeen today for follow-up."),
            ("word_names", f"Spoke with {{PERSON:{first}}}, the patient's sister, by phone."),
            ("word_names", f"Dr. {{DOCTOR:{first} {last}}} reviewed the films."),
            ("word_names", f"PATIENT NAME: {{PATIENT:{first.upper()} {last.upper()}}}"),
            ("word_names", f"{{PATIENT:{first} {last}}} is a 54-year-old seen for knee pain."),
        ]
        cases += [("word_traps", w) for w in words]
    return cases


# -- hand-written cases, by family --------------------------------------------------------------------
CASES: list[tuple[str, str]] = [
    # names and casing (Will / will / wIll / WILL)
    ("casing", "Today, I, [[wIll]] take a break, says {PATIENT:Will Turner}."),
    ("casing", "{PATIENT:WILL TURNER} was seen. He [[WILL]] return Friday."),
    ("casing", "patient {PATIENT:will turner} seen today, he [[will]] call back"),
    ("casing", "[[Will]] {PATIENT:Turner} need a ride? Asked by his wife {PERSON:Hope}."),
    ("casing", "Note from {PERSON:wILL} (son): dad [[will]] stay with me."),
    ("casing", "Mr. {PATIENT:Turner} [[will]] see Dr. {DOCTOR:Mark Feldman} next week."),
    ("casing", "{PATIENT:Grace Will} was told she [[may]] go home in ((May))."),
    ("casing", "[[Hope]], [[faith]] and [[grace]] were the themes of the chaplain visit with {PATIENT:Joy Patel}."),
    ("casing", "PT {PATIENT:MAY CHEN} [[MAY]] NEED REPEAT LABS"),
    ("casing", "pt {PATIENT:hope alvarez} says she [[hopes]] to walk again"),
    ("casing", "{PATIENT:McDonald}, {PATIENT:Ronald} (last, first) seen at 10:00."),
    ("casing", "Seen: {PATIENT:mcdonald}, {PATIENT:ronald}"),
    ("casing", "{PATIENT:DeShawn O'Neal-Watkins} and his brother {PERSON:LaMarcus} arrived."),

    # eponyms and named signs: not people
    ("eponyms", "History of [[Parkinson's disease]] and [[Hashimoto's thyroiditis]]."),
    ("eponyms", "Positive [[Murphy's sign]]; negative [[McBurney's point]] tenderness."),
    ("eponyms", "[[Baker's cyst]] behind the right knee. [[Homans' sign]] negative."),
    ("eponyms", "[[Bell's palsy]] in ((2021)); [[Graves' disease]] treated with RAI."),
    ("eponyms", "[[Crohn's disease]], [[Cushing's syndrome]] ruled out, [[Addison's]] considered."),
    ("eponyms", "[[Babinski]] downgoing, [[Kernig]] and [[Brudzinski]] negative."),
    ("eponyms", "[[Glasgow Coma Scale]] 15. [[Apgar]] 8 and 9."),
    ("eponyms", "[[Down syndrome]], [[Tourette]] tics, [[Raynaud's phenomenon]]."),
    ("eponyms", "Referred to Dr. {DOCTOR:Parkinson} for the [[Parkinson's]] clinic."),
    ("eponyms", "Dr. {DOCTOR:Murphy} confirmed a positive [[Murphy's sign]]."),
    ("eponyms", "[[Wilson's disease]] workup sent; Mr. {PATIENT:Wilson} agrees."),
    ("eponyms", "[[Hodgkin lymphoma]] in remission, per Dr. {DOCTOR:Lena Hodgkins}."),

    # clinical numbers that look like dates, phones or IDs
    ("clinical_numbers", "BP [[120/80]], HR [[72]], RR [[16]], SpO2 [[98]]% on RA."),
    ("clinical_numbers", "Strength [[5/5]] in all extremities; [[2/6]] systolic murmur."),
    ("clinical_numbers", "Pain [[8/10]], vision [[20/20]] OU, take [[1/2]] tab at bedtime."),
    ("clinical_numbers", "ICD-10 [[E11.9]], [[I10]], [[N18.3]]. CPT [[99214]]."),
    ("clinical_numbers", "NDC [[0071-0155-23]], LOINC [[4548-4]]."),
    ("clinical_numbers", "HbA1c [[7.2]]%, INR [[2.3]], LDL [[130]]-[[160]] mg/dL, eGFR [[58]]."),
    ("clinical_numbers", "Metformin [[500 mg]] BID; lisinopril [[10 mg]] daily."),
    ("clinical_numbers", "G[[2]]P[[1]], A&Ox[[3]], CN II-XII intact."),
    ("clinical_numbers", "Weight [[82.5]] kg, height [[175]] cm, BMI [[26.9]]."),
    ("clinical_numbers", "Lot [[R4417]] of the flu vaccine, given at ((09:15))."),
    ("clinical_numbers", "Fluids at [[125]] mL/h; urine output [[0.5]] mL/kg/h."),
    ("clinical_numbers", "QTc [[452]] ms, PR [[180]] ms, QRS [[98]] ms."),
    ("clinical_numbers", "Stage [[3/4]] pressure injury? Re-staged as stage [[2]]."),

    # dates
    ("dates", "Admitted {DATE:03/14/2026}, discharged {DATE:3/17/26}."),
    ("dates", "Seen on {DATE:14-Mar-2026} and again {DATE:March 21st}."),
    ("dates", "Next visit {DATE:Mar. 28}; labs on {DATE:the 2nd of April}."),
    ("dates", "DOB: {DATE:1/2/1950}"),
    ("dates", "DOB{DATE:01021950}"),
    ("dates", "s/p CABG ({DATE:2/2019}), PCI in {DATE:March 2021}."),
    ("dates", "Date of service: {DATE:2026-03-14}"),
    ("dates", "Imaging {DATE:03.14.2026}; repeat {DATE:14/03/2026}."),
    ("dates", "Started on {DATE:12/1}, stopped {DATE:12/9}."),
    ("dates", "Born {DATE:January 2, 1950}, married in ((1974))."),
    ("dates", "Symptoms since [[yesterday]], worse [[last week]], better [[today]]."),
    ("dates", "Fall at home on ((Christmas Day)); seen {DATE:Dec 26}."),
    ("dates", "seen {DATE:march 3} and {DATE:MARCH 10}"),
    ("dates", "Plan: recheck in [[3 months]], about {DATE:June 14, 2026}."),

    # ages
    ("ages", "{AGE:92} y/o female with CHF."),
    ("ages", "{AGE:94}yo M, lives alone."),
    ("ages", "A {AGE:ninety-two}-year-old man."),
    ("ages", "Age: {AGE:101}"),
    ("ages", "{AGE:97}F with a fall."),
    ("ages", "Mother is {AGE:93} and still drives."),
    ("ages", "[[45]]-year-old with chest pain; father died at [[67]]."),
    ("ages", "[[89]] y/o man, his wife is {AGE:90}."),
    ("ages", "Pt is a [[61]] yo female."),

    # contact details
    ("contacts", "Call {PHONE:(217) 555-0143} or cell {PHONE:217.555.0198}."),
    ("contacts", "Phone {PHONE:2175550143}, fax {FAX:217-555-0177}."),
    ("contacts", "Daughter's number: {PHONE:+1 217 555 0164} ext. ((22))"),
    ("contacts", "Email {EMAIL:rosa.delgado90@example.com} prefers email."),
    ("contacts", "Portal message from {EMAIL:will.t@example.org}."),
    ("contacts", "Profile {URL:https://www.facebook.com/rosa.delgado.90}"),
    ("contacts", "Logged in from {IP:192.168.14.27}."),
    ("contacts", "Tel:{PHONE:217-555-0111}Fax:{FAX:217-555-0112}"),
    ("contacts", "Cell\n{PHONE:(217)\n555-0143}"),

    # ID numbers
    ("ids", "MRN: {MRN:7731904}"),
    ("ids", "MRN#{MRN:7731904}, acct {ACCOUNT:0012345678}."),
    ("ids", "Med Rec No. {MRN:77-31904}"),
    ("ids", "SSN {SSN:123-45-6789}"),
    ("ids", "SSN: {SSN:123 45 6789}"),
    ("ids", "Member ID {HEALTH_PLAN:XGH492817301}"),
    ("ids", "Medicare # {HEALTH_PLAN:1EG4-TE5-MK73}"),
    ("ids", "DL# {LICENSE:D123-4567-8901}"),
    ("ids", "Plate {VEHICLE:7ABC123}, VIN {VEHICLE:1HGCM82633A004352}."),
    ("ids", "Pacemaker serial {DEVICE:PJN123456S}."),
    ("ids", "mrn{MRN:7731904}dob{DATE:01/02/1950}"),

    # places whose names are words, streets, ZIP codes, hospitals, employers
    ("places", "Lives in {CITY:Normal}, ((IL)) {ZIP:61761}. Neuro exam [[normal]]."),
    ("places", "Moved to {CITY:Reading}, ((PA)); needs [[reading]] glasses."),
    ("places", "From {CITY:Mobile}, ((AL)). Uses a [[mobile]] app for glucose."),
    ("places", "Visiting family in {CITY:Hope}, ((Arkansas))."),
    ("places", "Address: {STREET:1428 Elm Street}, Apt 3B, {CITY:Springfield}, ((IL)) {ZIP:62704}"),
    ("places", "Transferred from {HOSPITAL:St. Mary's Hospital} to {HOSPITAL:Mercy General}."),
    ("places", "Works at {ORGANIZATION:Acme Logistics} as a forklift driver."),
    ("places", "Lives in ((Florida)) in the winter, near {CITY:Naples}."),
    ("places", "Travelled to ((Mexico)) in ((2025)); no fevers."),

    # relatives
    ("relatives", "Her husband {PERSON:Frank} and son {PERSON:will} were at the bedside."),
    ("relatives", "Pt's mom, {PERSON:Rose}, gives history."),
    ("relatives", "daughter {PERSON:hope} brought the medication list"),
    ("relatives", "Lives with wife ({PERSON:Grace}) and grandson {PERSON:Max}."),
    ("relatives", "Brother {PERSON:Mark} has [[Marfan syndrome]]."),
    ("relatives", "Emergency contact: {PERSON:Sue Whitfield} (sister) {PHONE:217-555-0133}"),

    # broken, OCR-damaged and run-on text
    ("broken_text", "Pt {PATIENT:J0hn Sm1th} seen today."),
    ("broken_text", "Pt {PATIENT:Rob-\nert Lee} was seen."),
    ("broken_text", "PatientName:{PATIENT:MariaGonzalez}DOB:{DATE:01/02/1950}"),
    ("broken_text", "pt seen w/ wife {PERSON:mary}, c/o cp x2d, no sob"),
    ("broken_text", "patient {PATIENT:anna lee} seen on {DATE:march 3} for cough no fever no rash"),
    ("broken_text", "PT {PATIENT:ANNA LEE} SEEN {DATE:03/03/2026} C/O COUGH"),
    ("broken_text", "seen by Dr {DOCTOR:Ng}"),
    ("broken_text", "...and then the patient {PATIENT:Rosa Delgado} said that she would"),
    ("broken_text", "{PATIENT:Rosa Delgado}\t{DATE:03/14/2026}\t{MRN:7731904}"),
    ("broken_text", "- {PATIENT:Rosa Delgado}\n- {DATE:3/14/26}\n- f/u 2 wks"),
    ("broken_text", "per Dr.{DOCTOR:Alan Ng} pt ok to d/c"),
    ("broken_text", "Called pt ({PATIENT:Delgado}, {PATIENT:Rosa}) re: labs - no answer, LVM"),

    # names from many languages and with punctuation
    ("international_names", "Patient {PATIENT:Nguyen Van Minh} seen with interpreter."),
    ("international_names", "{PATIENT:Zhang Wei} and his wife {PERSON:Li Na} arrived."),
    ("international_names", "{PATIENT:Oluwaseun Adeyemi} reports improvement."),
    ("international_names", "{PATIENT:José Muñoz-Pérez} prefers Spanish."),
    ("international_names", "{PATIENT:Siobhán O'Connor} declined the flu shot."),
    ("international_names", "{PATIENT:Jean-Luc van der Berg} is here for a refill."),
    ("international_names", "{PATIENT:María de la Cruz} was seen by Dr. {DOCTOR:Aaliyah Al-Rashid}."),
    ("international_names", "{PATIENT:Priya Raghunathan} and Dr. {DOCTOR:Kwame Mensah}."),
    ("international_names", "{PATIENT:Zoë Ångström} visiting from ((Sweden))."),

    # form labels and signatures
    ("forms", "Name: {PATIENT:Rosa Delgado}\nSex: F\nPCP: Dr. {DOCTOR:Alan Ng}"),
    ("forms", "Electronically signed by: {DOCTOR:Alan Ng}, MD {DATE:03/14/2026} ((14:32))"),
    ("forms", "Attending: {DOCTOR:Ng}, {DOCTOR:Alan} | Resident: {DOCTOR:Priya Raghunathan}"),
    ("forms", "Patient Name __{PATIENT:Rosa Delgado}__ DOB __{DATE:01/02/1950}__"),
    ("forms", "Guarantor: {PERSON:Frank Mbeki}, relationship: spouse"),
    ("forms", "[[Name]]: [[Date]]: [[Signature]]: (blank form)"),

    # Known limits, scored and reported but not held against a release: two names that are both ordinary
    # words, with no title, label, relative or full name anywhere in the text. Only a reviewer can tell.
    ("known_limits", "[[Will]] [[Mark]] the site. {PATIENT:Will Mark} consented."),

    # one person, several mentions
    ("name_variants", "{PATIENT:Rosa Delgado} came in. Ms. {PATIENT:Delgado} reports {PATIENT:Rosa} slept well."),
    ("name_variants", "{PATIENT:Will Turner} ... later {PATIENT:Turner} and {PATIENT:Will} both appear."),
    ("name_variants", "Pt {PATIENT:R. Delgado} (initials {PATIENT:RD})."),
    ("name_variants", "{PATIENT:Rosa Delgado-Martinez}; Mrs. {PATIENT:Delgado-Martinez} agrees."),
]


def cases() -> list[TrickyCase]:
    out = []
    for i, (family, marked) in enumerate([*CASES, *_word_name_cases()]):
        out.append(parse(f"tricky-{i:04d}", family, marked))
    return out


# -- scoring -------------------------------------------------------------------------------------------
@dataclass
class FamilyScore:
    cases: int = 0
    gold: int = 0
    gold_hit: int = 0
    gold_held: int = 0                 # not replaced, but held as a review item: hidden until decided
    masked_chars: int = 0
    masked_in_gold: int = 0
    traps: int = 0
    traps_kept: int = 0
    traps_asked: int = 0               # left as written, but asked about in review

    @property
    def recall(self) -> float:
        return self.gold_hit / self.gold if self.gold else 1.0

    @property
    def precision(self) -> float:
        return self.masked_in_gold / self.masked_chars if self.masked_chars else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def traps_rate(self) -> float:
        return self.traps_kept / self.traps if self.traps else 1.0

    @property
    def caught(self) -> float:
        return (self.gold_hit + self.gold_held) / self.gold if self.gold else 1.0

    def row(self) -> dict:
        return {"cases": self.cases, "identifiers": self.gold, "recall": round(self.recall, 4),
                "precision": round(self.precision, 4), "f1": round(self.f1, 4),
                "held_for_review": self.gold_held, "caught": round(self.caught, 4),
                "leaks": self.gold - self.gold_hit - self.gold_held,
                "traps": self.traps, "traps_kept": round(self.traps_rate, 4), "traps_asked": self.traps_asked}


def score(engines: tuple[str, ...] = ("rules",), verify_engines: tuple[str, ...] = (), threshold: float = 0.3,
          selected: list[TrickyCase] | None = None) -> dict:
    """Recall: identifiers fully replaced. Precision: replaced characters that are identifiers. Traps:
    look-alikes left exactly as written. Both leaks and over-replacements are listed."""
    from .pipeline import DeidConfig, Deidentifier
    from .taxonomy import CLINICAL_TERMS

    deid = Deidentifier(DeidConfig(engines=engines, threshold=threshold, mode="safe_harbor", residual_scan=True,
                                   verify_engines=verify_engines, allow_list=tuple(CLINICAL_TERMS)))
    families: dict[str, FamilyScore] = defaultdict(FamilyScore)
    total = FamilyScore()
    leaks, over = [], []
    by_type, by_type_hit = Counter(), Counter()
    t0 = time.perf_counter()
    for case in selected or cases():
        note = case.note
        res = deid.process(note.text, group_id=note.note_id, doc_id=note.note_id)
        masked = [False] * len(note.text)
        for r in res.replacements:
            if r.action != "keep":
                s, e = res.to_original(r.start, r.end)
                for i in range(s, e):
                    masked[i] = True
        held = list(masked)
        for item in res.review:
            s, e = res.to_original(item["start"], item["end"])
            for i in range(s, e):
                held[i] = True
        in_gold, ignored = [False] * len(note.text), [False] * len(note.text)
        for s, e in note.ignore:
            ignored[s:e] = [True] * (e - s)
        for fs in (families[case.family], total):
            fs.cases += 1
        for gs, ge, ent in note.gold:
            in_gold[gs:ge] = [True] * (ge - gs)
            s, e = scored_span(note.text, gs, ge, ent)
            hit = all(masked[s:e])
            in_review = not hit and all(held[s:e])
            by_type[ent] += 1
            by_type_hit[ent] += hit
            for fs in (families[case.family], total):
                fs.gold += 1
                fs.gold_hit += hit
                fs.gold_held += in_review
            if not hit and not in_review:
                leaks.append({"case": note.note_id, "family": case.family, "type": ent, "text": note.text[s:e],
                              "context": note.text.replace("\n", " / ")})
        for s, e in case.traps:
            kept = not any(masked[s:e])
            asked = kept and any(held[s:e])
            for fs in (families[case.family], total):
                fs.traps += 1
                fs.traps_kept += kept
                fs.traps_asked += asked
            if not kept:
                over.append({"case": note.note_id, "family": case.family, "text": note.text[s:e],
                             "context": note.text.replace("\n", " / ")})
        for i, m in enumerate(masked):
            if m and not ignored[i] and not note.text[i].isspace():
                for fs in (families[case.family], total):
                    fs.masked_chars += 1
                    fs.masked_in_gold += in_gold[i]
    return {"engines": "+".join(engines), "verify": "+".join(verify_engines) or "none",
            "ms_per_case": round(1000 * (time.perf_counter() - t0) / max(total.cases, 1), 1),
            "total": total.row(), "families": {k: v.row() for k, v in sorted(families.items())},
            "recall_by_type": {t: round(by_type_hit[t] / by_type[t], 4) for t in sorted(by_type)},
            "leaks": leaks, "over_replaced": over}


def to_markdown(result: dict) -> str:
    lines = [f"Detectors: {result['engines']}; second check: {result['verify']}\n",
             "| Family | Cases | Identifiers | Recall | Precision | F1 | Held for review | Leaks | Traps | "
             "Traps kept | Traps asked |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, r in [*result["families"].items(), ("**all**", result["total"])]:
        def pct(key: str, r=r) -> str:
            return "—" if r["identifiers"] == 0 else f"{r[key]:.1%}"
        lines.append(f"| {name} | {r['cases']} | {r['identifiers']} | {pct('recall')} | {pct('precision')} | "
                     f"{pct('f1')} | {r['held_for_review']} | {r['leaks']} | {r['traps']} | {r['traps_kept']:.1%} | "
                     f"{r['traps_asked']} |")
    return "\n".join(lines)
