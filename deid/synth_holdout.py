"""Held-out synthetic notes: templates and value formats the engine was not tuned on.

`deid/synth.py` has four templates, and the rules and name linking were tuned against them, so
100% recall there is an upper bound. This corpus uses eight other document styles (intake form,
discharge summary, portal message, lab report, pediatric note, pharmacy note, imaging report,
social work note) and value formats the first corpus does not use ("03-Mar-2026", "the 3rd of
March", "MRN-204819", "Apt 4B", licence plates, accession numbers, DEA numbers). It also holds
clinical words that look like names (Foley, Gram, Apgar, Bell palsy) and must stay readable.

All values come from Faker with a fixed seed, the same on every computer and every day
(deid/synth.py, D-40): no real patient data. Gold labels are the canonical
types of deid/taxonomy.py; `IGNORE` marks text that is neither penalized nor required (states).
Used by the Test lab (`app/engine`) and by benchmark/compare_baseline.py.
"""

from __future__ import annotations

import random

from faker import Faker

from .synth import IGNORE, Note, _Builder, _strftime, date_between_years, date_of_birth, same_notes_everywhere

NOT_NAMES = ["Foley catheter", "Gram stain", "Apgar scores 8 and 9", "Bell palsy", "Glasgow Coma Scale 15",
             "Wilson disease", "Lasix 40 mg", "Eliquis 5 mg twice daily", "Tylenol as needed", "Babinski sign"]
DX = ["community-acquired pneumonia", "type 2 diabetes mellitus", "atrial fibrillation", "asthma exacerbation",
      "acute kidney injury", "cellulitis of the left leg", "major depressive disorder", "COPD"]
CLINIC = ["Pediatrics", "Family Medicine", "Cardiology", "Urgent Care", "Imaging Center", "Pharmacy"]
RELATIVE = ["mother", "father", "grandmother", "aunt", "stepfather", "partner"]


class HoldoutCorpus:
    def __init__(self, seed: int = 101):
        self.rng = random.Random(seed)
        self.f = same_notes_everywhere(Faker("en_US"))
        self.f.seed_instance(seed)

    # -- values ----------------------------------------------------------------------
    def date(self) -> str:
        d = date_between_years(self.f, 3)
        fmt = self.rng.choice(["%d-%b-%Y", "%m-%d-%Y", "%A, %B %-d, %Y", "%-m/%-d", "%b %d %Y", "%Y/%m/%d"])
        return _strftime(d, fmt)

    def ordinal_date(self) -> str:
        d = date_between_years(self.f, 3)
        suffix = "th" if 11 <= d.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
        return f"the {d.day}{suffix} of {d.strftime('%B')}"

    def dob(self) -> str:
        d = date_of_birth(self.f, 1, 85)
        return _strftime(d, self.rng.choice(["%m/%d/%Y", "%d-%b-%Y", "%B %-d, %Y"]))

    def phone(self) -> str:
        a, b, c = self.rng.randint(201, 989), self.rng.randint(200, 999), self.rng.randint(0, 9999)
        return self.rng.choice([f"({a}) {b}-{c:04d}", f"+1 {a} {b} {c:04d}", f"1-{a}-{b}-{c:04d}", f"{a}/{b}-{c:04d}"])

    def mrn(self) -> str:
        n = self.rng.randint(100000, 9999999)
        return self.rng.choice([f"MRN-{n}", f"{n:08d}", f"HX{n}", f"{n // 1000}-{n % 1000:03d}"])

    def clinic(self) -> str:
        return f"{self.f.last_name()} {self.rng.choice(CLINIC)}"

    def street(self) -> str:
        s = self.f.street_address()
        return s if self.rng.random() < 0.6 else f"{s.split(' Apt.')[0].split(' Suite')[0]}, Apt {self.rng.randint(1, 30)}{self.rng.choice('ABCD')}"

    # -- templates -------------------------------------------------------------------
    def _intake_form(self, nid: str) -> Note:
        f, r = self.f, self.rng
        b = _Builder()
        b.lit("NEW PATIENT INTAKE\nPatient: ").phi(f.name(), "PATIENT").lit("\nEmail: ").phi(f.free_email(), "EMAIL")
        b.lit("\nPhone: ").phi(self.phone(), "PHONE").lit("\nAddress: ").phi(self.street(), "STREET").lit(", ")
        b.phi(f.city(), "CITY").lit(", ").phi(f.state_abbr(), IGNORE).lit(" ").phi(f.zipcode(), "ZIP")
        b.lit("\nMRN: ").phi(self.mrn(), "MRN").lit("\nVisit date: ").phi(self.date(), "DATE")
        b.lit("\nDate of birth: ").phi(self.dob(), "DATE").lit("\nDriver's license: ")
        b.phi(f"{r.choice('ABCDFGHKLMNPRSTW')}{r.randint(1000000, 9999999)}", "LICENSE")
        b.lit("\nEmergency contact: ").phi(f.name(), "PERSON").lit(f" ({r.choice(RELATIVE)}) ").phi(self.phone(), "PHONE")
        b.lit("\nInsurance: Group ").phi(f"G{r.randint(10000, 99999)}", "HEALTH_PLAN").lit(", member ")
        b.phi(f"{r.choice(['W', 'YRH', 'MCD'])}{r.randint(100000000, 999999999)}", "HEALTH_PLAN")
        b.lit(f"\nReason for visit: {r.choice(DX)}; {r.choice(NOT_NAMES)}.\n")
        return b.build(nid)

    def _discharge_summary(self, nid: str) -> Note:
        f, r = self.f, self.rng
        first, last = f.first_name(), f.last_name()
        consult = f.last_name()
        b = _Builder()
        b.lit("DISCHARGE SUMMARY\n").phi(f"{last.upper()}, {first.upper()}", "PATIENT").lit("  #")
        b.phi(self.mrn(), "MRN").lit("\nAdmitted ").phi(self.date(), "DATE").lit(", discharged ").phi(self.date(), "DATE")
        b.lit("\n\nHospital course: ").phi(first, "PATIENT").lit(f" was admitted with {r.choice(DX)}. ")
        b.lit("Cardiology (").phi(consult, "DOCTOR").lit(") was consulted on ").phi(self.ordinal_date(), "DATE")
        b.lit(f". A {r.choice(NOT_NAMES)} was used. ")
        b.lit("Discharged home with ").phi(f.first_name(), "PERSON").lit(f", her {r.choice(RELATIVE)}.\n")
        b.lit("Follow-up: ").phi(f"Dr. {f.first_name()} {f.last_name()}", "DOCTOR").lit(" at ").phi(self.clinic(), "HOSPITAL")
        b.lit(", ").phi(self.street(), "STREET").lit(", ").phi(f.city(), "CITY").lit(" in 1 week.\n")
        b.lit("Dictated by ").phi(f"{f.last_name()}, {f.first_name()} MD", "DOCTOR").lit(" on ").phi(self.date(), "DATE").lit("\n")
        return b.build(nid)

    def _portal_message(self, nid: str) -> Note:
        f, r = self.f, self.rng
        first, last = f.first_name(), f.last_name()
        b = _Builder()
        email = f"{first.lower()}.{last.lower()}{r.randint(1, 99)}@{f.free_email_domain()}"
        b.lit("From: ").phi(f"{first} {last}", "PATIENT").lit(" <").phi(email, "EMAIL").lit(">\nSent: ")
        b.phi(self.date(), "DATE").lit(f" {r.randint(7, 11)}:{r.randint(10, 59)} AM\nTo: ")
        b.phi(self.clinic(), "HOSPITAL").lit(" nurse line\nSubject: refill question\n\n")
        b.lit("Hi, this is ").phi(first, "PATIENT").lit(". My cell changed, it is now ").phi(self.phone(), "PHONE")
        b.lit(f". I ran out of {r.choice(NOT_NAMES)}. My husband ").phi(f.first_name_male(), "PERSON")
        b.lit(" can pick it up. Thanks,\n").phi(first, "PATIENT").lit("\n\nPortal link: ")
        b.phi(f"https://mychart.{f.domain_word()}.org/msg?id={r.randint(100000, 999999)}", "URL").lit("\n")
        return b.build(nid)

    def _lab_report(self, nid: str) -> Note:
        f, r = self.f, self.rng
        b = _Builder()
        b.lit("LABORATORY REPORT\nPatient ID: ").phi(self.mrn(), "MRN").lit("   Accession: ")
        b.phi(f"S{r.randint(20, 26)}-{r.randint(10000, 99999)}", "ID").lit("\nName: ").phi(f.name(), "PATIENT")
        b.lit("   Sex: F   DOB: ").phi(self.dob(), "DATE").lit("\nCollected: ").phi(self.date(), "DATE")
        b.lit(f" {r.randint(6, 20):02d}:{r.randint(0, 59):02d}\nOrdering physician: ")
        b.phi(f"{f.last_name().upper()}, {f.first_name().upper()}", "DOCTOR").lit(" MD\nPerforming lab: ")
        b.phi(f"{f.last_name()} Reference Laboratory", "ORGANIZATION").lit(", ").phi(f.city(), "CITY")
        b.lit(f"\n\nWBC 7.2  Hgb 12.9  Plt 251\n{r.choice(['Gram stain: no organisms seen.', 'Culture: no growth at 48 hours.'])}\n")
        b.lit("Results called to ").phi(f.first_name(), "PERSON").lit(" RN at ").phi(self.phone(), "PHONE").lit(".\n")
        return b.build(nid)

    def _pediatric_note(self, nid: str, *, preview: bool = False) -> Note:
        f, r = self.f, self.rng
        child, fam = f.first_name(), f.last_name()
        b = _Builder()
        if preview:
            visit = date_between_years(f, 3)
            from faker.providers.date_time import change_year
            birth = change_year(visit, -r.randint(6, 10))
            dob, seen = birth.strftime("%B %d, %Y"), visit.strftime("%m-%d-%Y")
        else:
            dob, seen = self.dob(), self.date()
        b.lit("WELL CHILD VISIT\n").phi(f"{child} {fam}", "PATIENT").lit(", DOB ").phi(dob, "DATE")
        b.lit(", seen ").phi(seen, "DATE").lit("\nMother: ").phi(f"{f.first_name_female()} {fam}", "PERSON")
        b.lit(" (cell ").phi(self.phone(), "PHONE").lit(")\nAttends ").phi(f"{f.last_name()} Elementary", "ORGANIZATION")
        b.lit(" in ").phi(f.city(), "CITY").lit(".\n\nBirth history: term, Apgar scores 8 and 9. ")
        b.lit("Lives with mom, older brother ").phi(f.first_name_male(), "PERSON").lit(" and grandmother ")
        b.phi(f.first_name_female(), "PERSON").lit(", who is ").phi(str(r.randint(90, 97)), "AGE").lit(".\n")
        topic = "school progress" if preview else r.choice(NOT_NAMES)
        b.lit(f"Plan: vaccines today, {topic} discussed. Next visit with Dr. ").phi(f.last_name(), "DOCTOR").lit(".\n")
        return b.build(nid)

    def _pharmacy_note(self, nid: str) -> Note:
        f, r = self.f, self.rng
        b = _Builder()
        b.lit("PHARMACY CONSULT\nRx #").phi(str(r.randint(1000000, 9999999)), "ID").lit(" for ").phi(f.name(), "PATIENT")
        b.lit("\nPrescriber: ").phi(f"{f.first_name()} {f.last_name()}", "DOCTOR").lit(", DEA ")
        b.phi(f"{r.choice('ABFM')}{r.choice('ABCDEFGHJKLMNPRSTW')}{r.randint(1000000, 9999999)}", "LICENSE")
        b.lit("\nDispensing pharmacy: ").phi(f"{f.last_name()} Pharmacy", "ORGANIZATION").lit(", fax ").phi(self.phone(), "FAX")
        b.lit(f"\nInteraction check: {r.choice(NOT_NAMES)} with warfarin. Patient counseled on ")
        b.phi(self.date(), "DATE").lit("; pharmacist ").phi(f.name(), "PERSON").lit(".\n")
        return b.build(nid)

    def _imaging_report(self, nid: str) -> Note:
        f, r = self.f, self.rng
        b = _Builder()
        b.lit("CT CHEST WITH CONTRAST\nAccession #").phi(f"{r.randint(10000000, 99999999)}", "ID")
        b.lit("   Exam date: ").phi(self.date(), "DATE").lit("\nPatient: ").phi(f.name(), "PATIENT").lit(", age ")
        b.phi(str(r.randint(90, 101)), "AGE").lit("\nReferring: Dr. ").phi(f.name(), "DOCTOR").lit(", ")
        b.phi(self.clinic(), "HOSPITAL").lit("\n\nFindings: right lower lobe consolidation. Pacemaker present (model ")
        b.lit("Azure XT, serial ").phi(f"{r.choice(['RNB', 'PJN'])}{r.randint(100000, 999999)}", "DEVICE").lit(").\n")
        b.lit("Images sent to workstation ").phi(f.ipv4_private(), "IP").lit(".\nRead by ").phi(f.name(), "DOCTOR").lit(", MD.\n")
        return b.build(nid)

    def _social_work(self, nid: str) -> Note:
        f, r = self.f, self.rng
        pt_first, pt_last = f.first_name(), f.last_name()
        b = _Builder()
        b.lit("SOCIAL WORK NOTE ").phi(self.date(), "DATE").lit("\nMet with ").phi(f"{pt_first} {pt_last}", "PATIENT")
        b.lit(" at bedside. Lives alone at ").phi(self.street(), "STREET").lit(", ").phi(f.city(), "CITY").lit(", ")
        b.phi(f.state(), IGNORE).lit(" ").phi(f.zipcode(), "ZIP").lit(". Drives a 2014 sedan, plate ")
        b.phi(f"{r.randint(1, 9)}{''.join(r.choice('ABCDEFGHJKLMNPRSTVWXYZ') for _ in range(3))}{r.randint(100, 999)}", "VEHICLE")
        b.lit(". Works as a cashier at ").phi(f"{f.last_name()} Hardware", "ORGANIZATION").lit(". Daughter ")
        b.phi(f.first_name_female(), "PERSON").lit(" lives in ").phi(f.city(), "CITY").lit(" and visits on weekends. ")
        b.lit("Contact her at ").phi(f.free_email(), "EMAIL").lit(".\nSSN on file ending ").phi(f"{r.randint(1000, 9999)}", "SSN")
        b.lit(". Referred to ").phi(f"{f.last_name()} Community Services", "ORGANIZATION").lit(".\n")
        return b.build(nid)

    def generate(self, n: int, *, preview: bool = False) -> list[Note]:
        from functools import partial
        pediatric = partial(self._pediatric_note, preview=preview)
        makers = [self._intake_form, self._discharge_summary, self._portal_message, self._lab_report,
                  pediatric, self._pharmacy_note, self._imaging_report, self._social_work]
        return [makers[i % len(makers)](f"holdout-{i:04d}") for i in range(n)]
