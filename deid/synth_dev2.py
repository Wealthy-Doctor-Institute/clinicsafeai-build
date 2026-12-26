"""A second development set, written after the rules of the first and from other material (2026-12-22).

`deid/synth_dev.py` was used to find causes, so its score says little about unseen notes. This one has other
kinds of document, other people, places, employers, instruments and phrases; its first score, before any rule was
changed for it, is the honest estimate (in the report of 2026-12-22). Marks as in `deid/synth_tricky.py`.
"""

from __future__ import annotations

import random
from datetime import timedelta

from .synth_dev import DevCorpus, _ordinal
from .synth_tricky import TrickyCase, parse

_FIRST = ("Rosalind Ezekiel Marguerite Dashiell Winifred Leopold Ottilie Barnaby Philippa Thaddeus Nkechi Olumide Zainab Ibrahim Mei-Ling Jun Hiroshi "
          "Anneliese Matthias Sinéad Cathal Paloma Joaquín Araceli Evaristo Ruta Tomasz Halina Bogdan Ximena Lourdes Tevita Sione Ama Kofi Desta Bekele "
          "Parveen Imran Shabnam Vikram Deepika Sanjay Phuong Khanh Trinh Rafael Luciana Caetano Giorgos Athena Ayşe Kerem Naledi Thabo Solveig Anders "
          "Danielle Marcus Stephanie Gregory Melissa Kevin Andrea Craig Theresa Dwayne Latoya Terrence").split()
_LAST = ("Abernathy Blankenship Cruikshank Dillard Eastman Fairweather Goodnight Hollingsworth Isenberg Jankowski Kirkpatrick Lachance MacKenzie Nakagawa "
         "O'Donoghue Papadakis Quiñones Rosenthal Stanislawski Thornbury Umeh Valdivieso Westergaard Xiong Yamaguchi Zielinski Adeleke Bhattacharya Choudhury "
         "Diallo Estévez Fofanah Guerrero-Luna Hashemi Iwu Jimenez Khalil Lopes Mbeki Naidoo Osei Pillai Rahimi Siddiqui Tavares Ung Vaidya Wongsakul Yeboah "
         "Zhu St. Clair Van Houten Le Do Ma Ho Park Kim Lee Chu").replace("St. Clair", "St.Clair").replace("Van Houten", "VanHouten").split()
_CITIES = ["Kalispell", "Broken Arrow", "Chillicothe", "Oconomowoc", "Pascagoula", "Rancho Cucamonga", "Sleepy Eye", "Mechanicsburg", "Waxahachie", "Kenai",
           "Fond du Lac", "Las Cruces", "Bangor", "Snohomish", "El Centro", "Winston-Salem", "Mount Airy", "Apple Valley"]
_ST = ["MT", "OK", "OH", "WI", "MS", "MN", "PA", "TX", "AK", "ME", "FL", "GA"]
_ROADS = ["Wisteria Way", "S. Cottonwood St", "Old Post Rd", "NW 23rd Ave", "Bluebird Cir", "Highway 12", "Mulberry Street", "Tamarack Blvd", "E Main St", "Heron Pt",
          "Camino del Sol", "Frederick Douglass Blvd", "County Rd 440"]
_SITES = ["Pine Barrens Community Hospital", "Good Samaritan", "St. Luke's-Roosevelt", "Ashgrove Pediatrics", "Mount Tabor Medical Center", "Tidewater Cardiology Associates",
          "VA Black Hills", "Riverbend Women's Clinic", "Children's Mercy", "North Fork Orthopedics", "Kaiser Sunnyside", "UCSF", "MGH", "Bayfront Dialysis"]
_WORKS = ["Hobby Lobby", "Bechtel", "Lone Star Steakhouse", "United Parcel Service", "Gulf Coast Marine LLC", "Fairbanks Morse", "City of Bangor", "Dollar General",
          "Peterbilt", "Kroger", "Sacred Heart Parish", "Boeing", "Waffle House", "Smithfield"]
_DRUG = ["Xarelto 20 mg", "Zoloft 50 mg daily", "amiodarone gtt 0.5 mg/min", "Levophed 8 mcg/min", "Rocephin 1 g IV", "Humalog sliding scale", "prednisone 40 mg taper",
         "Suboxone 8-2 mg", "Trelegy Ellipta", "Entresto 24/26 mg BID", "Ozempic 0.5 mg weekly", "Flomax 0.4 mg", "Botox 155 units", "Restasis", "latanoprost OU qHS"]
_TRAPS = ["Cheyne-Stokes respirations", "Levine grade II/VI murmur", "Kussmaul breathing", "Osler nodes", "Janeway lesions", "Roth spots", "Virchow's node", "Cullen's sign",
          "Tenckhoff catheter", "Dobhoff tube", "Mallory-Weiss tear", "Zenker's diverticulum", "Peyronie's disease", "Stevens-Johnson syndrome", "Colles fracture",
          "Jones fracture", "Boxer's fracture", "Osgood-Schlatter", "Ehlers-Danlos", "Addison's disease", "Stevens-Johnson", "Glasgow Coma Scale 14", "Epworth 11",
          "Rinne and Weber normal", "Ishihara plates 12/12", "Goldmann tonometry", "Schirmer 4 mm", "Tanner stage 3", "Apgar 9 and 9"]


class _P:
    def __init__(self, r: random.Random):
        self.first, self.last, self.sex = r.choice(_FIRST), r.choice(_LAST), r.choice("FM")
        self.mi = r.choice("ABCDEFGHJKLMNPRSTW")

    @property
    def full(self) -> str:
        return f"{self.first} {self.last}"


class SecondCorpus(DevCorpus):
    """The values of the first set in other hands: its dates and telephone numbers, everything else new."""

    def __init__(self, seed: int = 1):
        super().__init__(seed)
        self.r = random.Random(f"second-{seed}")

    def p(self) -> _P:
        return _P(self.r)

    def dr(self) -> str:
        p, r = self.p(), self.r
        return r.choice([f"Dr. {{DOCTOR:{p.last}}}", f"Dr {{DOCTOR:{p.first} {p.last}}}", f"{{DOCTOR:{p.full}}} MD", f"{{DOCTOR:{p.first} {p.mi} {p.last}}}, DO",
                         f"{{DOCTOR:{p.last}}}, {{DOCTOR:{p.first}}} (attending)".replace("}, {DOCTOR:", ", ") if r.random() < 0.3 else f"Dr. {{DOCTOR:{p.first[0]} {p.last}}}"])

    def place(self) -> str:
        return "{CITY:" + self.r.choice(_CITIES) + "}"

    def addr(self) -> str:
        r = self.r
        return f"{{STREET:{r.randint(1, 9999)} {r.choice(_ROADS)}}} {self.place()} (({r.choice(_ST)})) {{ZIP:{r.randint(10000, 99399)}}}"

    def t(self) -> str:
        return f"[[{self.r.choice(_TRAPS)}]]"

    def rx(self) -> str:
        return f"[[{self.r.choice(_DRUG)}]]"

    def site(self) -> str:
        return "{HOSPITAL:" + self.r.choice(_SITES) + "}"

    # -- documents -----------------------------------------------------------------------------------------
    def ems(self) -> str:
        r, p = self.r, self.p()
        return (f"EMS RUN REPORT\nIncident #: {{ID:{r.randint(20, 26)}-{r.randint(100000, 999999)}}}  Unit: [[Medic 7]]  Date: {self.date(None, False)}\nDispatched 0412  On scene 0421  At hospital 0502\n"
                f"Scene address: {self.addr()}\nPt: {{PATIENT:{p.last}}}, {{PATIENT:{p.first}}}  {r.randint(20, 89)} {p.sex}\n"
                f"Narrative: Dispatched for chest pain. Pt found seated in kitchen by neighbor {{PERSON:{self.p().full}}}. GCS 15. BP 162/94, HR 110 irreg, [[12-lead]] shows AFib RVR. ASA 324 mg PO, NTG 0.4 SL x2. "
                f"Pt states his cardiologist is {self.dr()}. Transported to {self.site()}. Report to RN {{DOCTOR:{self.p().first}}}. Crew: {{PERSON:{self.p().full}}} EMT-P, {{PERSON:{self.p().first[0]}. {self.p().last}}} EMT.\n")

    def fax_cover(self) -> str:
        p = self.p()
        return (f"FAX\nTO: {self.site()} [[Medical Records]]   FAX: {self.phone('FAX')}\nFROM: {{PERSON:{self.p().full}}}, [[Referral Coordinator]]   PHONE: {self.phone()}\nDATE: {self.date(None, False)}   PAGES: 7 including cover\n"
                f"RE: records request for {{PATIENT:{p.full}}}, DOB {self.dob()}\n\nPlease send last office note, [[Echo]] and [[PFTs]]. Patient has an appt with {self.dr()} on {self.date()}.\n"
                f"CONFIDENTIALITY NOTICE: This facsimile contains information protected by [[HIPAA]].\n")

    def chat(self) -> str:
        r, a, b, p = self.r, self.p(), self.p(), self.p()
        return (f"{{DOCTOR:{a.full}}}  8:02 AM\nmorning! {{PATIENT:{p.last}}} in 12 is asking when she can go home\n{{DOCTOR:{b.full}}}  8:04 AM\nwaiting on PT eval, prob {r.choice(['tmrw', 'Friday'])}. can u ask {{DOCTOR:{self.p().first}}} from [[case mgmt]] to call the daughter\n"
                f"{{DOCTOR:{a.first}}} {{DOCTOR:{a.last}}}  8:05 AM\n".replace("} {DOCTOR:", " ") +
                f"will do. her daughter {{PERSON:{self.p().first}}} is flying in from {self.place()} {self.date()}\n{{DOCTOR:{b.first}}}  8:11 AM\nok thx. also K was 3.1, gave [[KCl 40 mEq]], repeat at 1400. {self.t()} on exam btw\n")

    def visit_transcript(self) -> str:
        r, p, d = self.r, self.p(), self.p()
        return (f"Doctor: Good morning, {{PATIENT:{p.first}}}. I'm Dr. {{DOCTOR:{d.last}}}. What brings you in?\nPatient: My knee. I slipped at work, at {{ORGANIZATION:{r.choice(_WORKS)}}}, on {self.date()}.\nDoctor: Which knee?\n"
                f"Patient: The left. {{PERSON:{self.p().first}}}, my husband, drove me to {self.site()} and they did an X-ray.\nDoctor: Did they mention a [[Baker's cyst]]?\nPatient: No. They gave me {self.rx()}. I'm still at the {{STREET:{r.randint(10, 999)} {r.choice(_ROADS)}}} address if you mail anything.\n"
                f"Doctor: Okay. Let's do a [[Lachman test]]. Any trouble since {{DATE:{r.choice(['Thanksgiving', 'Labor Day'])}}}?\nPatient: Only stairs. My number is {self.phone()} now.\n".replace("{DATE:Thanksgiving}", "((Thanksgiving))").replace("{DATE:Labor Day}", "((Labor Day))"))

    def fmla(self) -> str:
        r, p = self.r, self.p()
        d = self.day()
        return (f"CERTIFICATION OF HEALTH CARE PROVIDER (FMLA)\n(1) Employer name: {{ORGANIZATION:{r.choice(_WORKS)}}}\n(2) Employee name (First Middle Last): {{PATIENT:{p.first} {p.mi}. {p.last}}}\n(3) Employee ID: {{ID:{r.randint(100000, 999999)}}}\n"
                f"(4) Provider's name: {{DOCTOR:{self.p().full}}}   Type of practice: [[Orthopedic Surgery]]\n(5) Provider address: {self.addr()}   Tel: {self.phone()}   Fax: {self.phone('FAX')}\n"
                f"(6) Condition began: {self.date(d, False)}   Probable duration: 8 weeks\n(7) Dates treated: {self.date(d + timedelta(days=3))}, {self.date(d + timedelta(days=17))}, {self.date(d + timedelta(days=31))}\n"
                f"(8) Will the employee be incapacitated for a single continuous period? Yes, {self.date(d)} to {self.date(d + timedelta(days=56))}\n(9) Medical facts: [[Colles fracture]] s/p ORIF, no lifting > 5 lb.\n")

    def statement(self) -> str:
        r, p = self.r, self.p()
        rows = "\n".join(f"{self.date(None, False)}   Office visit, est pt, level {r.randint(3, 4)}   [[9921{r.randint(3, 4)}]]   $ {r.randint(90, 400)}.00   {self.dr()}" for _ in range(2))
        return (f"PATIENT STATEMENT\nAccount No. {{ACCOUNT:{r.randint(1000000, 99999999)}}}   Statement date {self.date(None, False)}   Amount due $ {r.randint(20, 900)}.{r.randint(10, 99)}\nGuarantor: {{PERSON:{self.p().full}}}\n{{PATIENT:{p.full}}}\n{self.addr()}\n\n{rows}\n"
                f"Insurance payment ((Blue Cross)) -$ 121.40\nPay online at {{URL:https://pay.{r.choice(['ashgrove', 'tidewater'])}health.com/{r.randint(10000, 99999)}}} or call {self.phone()}. Card ending {{ACCOUNT:{r.randint(1000, 9999)}}} on file.\n")

    def icu(self) -> str:
        r, p = self.r, self.p()
        return (f"MICU PROGRESS NOTE   HD#6   {self.date()}\n{{PATIENT:{p.last}}} is a {r.randint(30, 89)}M w/ [[Child-Pugh C]] cirrhosis, [[C. diff]], septic shock 2/2 [[E. coli]] bacteremia.\nOvernight: Tmax 38.4, MAP 62-70 on {self.rx()}.\n"
                f"Neuro: RASS -2, CPOT 1, on propofol 20.\nCV: HR 98, CI 2.4, [[Levophed]] 6. TTE {self.date()}: EF 45%.\nPulm: AC/VC 18/420/50%/8, P/F 180. ABG 7.31/44/82/21. [[Kerley B]] on CXR.\nGI: TF [[Osmolite]] @ 40. MELD 31.\nRenal: Cr 2.8 (b/l 0.9), CRRT, I/O +1.2L.\nID: [[Zosyn]] D4/14, Vanc trough 17.2. Cx {self.date()} GNR.\nHeme: Hgb 7.4 <- 8.1, plt 44.\n"
                f"Lines: R IJ [[Cordis]] ({self.date()}), L rad A-line.\nCode: Full. Surrogate: wife {{PERSON:{self.p().first}}} {self.phone()}.\nD/w [[Hepatology]] ({{DOCTOR:{self.p().last}}}) and family. {{DOCTOR:{self.p().full}}}, PGY-3, pager {{PHONE:{r.randint(200, 999)}-{r.randint(1000, 9999)}}}\n")

    def eye(self) -> str:
        r, p = self.r, self.p()
        return (f"OPHTHALMOLOGY CLINIC\n{{PATIENT:{p.full}}} | {r.randint(20, 88)} y/o | seen {self.date(None, False)} by {self.dr()}\nCC: floaters OD x 3 days\nVa cc: OD [[20/40]] PH [[20/25]], OS [[20/20]]. IOP 14/16 [[Goldmann]]. Pupils: no APD.\nSLE: 1+ NS OU. [[Shafer's sign]] neg. DFE: [[Weiss ring]] OD, no tear.\n"
                f"HVF [[24-2]] {self.date()}: full. [[Amsler grid]] given.\nA/P: PVD OD. RD precautions. Referred by optometrist {{DOCTOR:{self.p().full}}}, OD, {self.place()}. RTC 6 wks.\n")

    def dental(self) -> str:
        r, p = self.r, self.p()
        return (f"DENTAL TREATMENT NOTE\nPatient: {{PATIENT:{p.first} {p.last}}}    Chart #: {{MRN:{r.randint(10000, 99999)}}}\n{self.date(None, False)}  #19 MOD composite, shade [[A2]]. 1 carp [[Septocaine]] 4% w/ epi [[1:100k]]. Isolated w/ [[Isodry]]. Pt tol well. Next: #30 crown w/ Dr {{DOCTOR:{self.p().last}}} {self.date()}.\n"
                f"Medical alert: [[Coumadin]]; INR on file from {self.dr()}. Ins: [[Delta Dental]] PPO, subscriber {{PERSON:{self.p().full}}}, SSN xxx-xx-{{SSN:{r.randint(1000, 9999)}}}.\n".replace("[[Delta Dental]]", "((Delta Dental))"))

    def anesthesia(self) -> str:
        r, p = self.r, self.p()
        return (f"ANESTHESIA RECORD\n{{PATIENT:{p.last.upper()} {p.first.upper()}}}   MRN {{MRN:{r.randint(1000000, 9999999)}}}   {r.randint(30, 88)}{p.sex}   ASA [[3]]   NKDA\nProc: R THA   Surgeon: {{DOCTOR:{self.p().last}}}   Anes: {{DOCTOR:{self.p().last}}} / {{DOCTOR:{self.p().last}}} CRNA\n"
                f"Induction 0738: propofol 150, roc 50, [[Mac 3]], grade [[1]] view, 7.5 ETT @ 22. [[Bair Hugger]]. [[A-line]] L radial x1. EBL 300. LR 1800.\nEmergence uneventful, [[TOF]] 4/4, [[sugammadex]] 200. To PACU 1012. Report to {{DOCTOR:{self.p().first} {self.p().last[0]}}} RN.\n")

    def genetics(self) -> str:
        r, p = self.r, self.p()
        k = [self.p() for _ in range(4)]
        his = "her" if p.sex == "F" else "his"
        return (f"{self.site()}\n[[Cancer Genetics]]\n{self.date(None, False)}\n\nDear Ms. {{PATIENT:{p.last}}},\n\nIt was a pleasure to meet you and your partner, {{PERSON:{k[0].first}}}, on {self.date()}. You were referred by {self.dr()} because your sister {{PERSON:{k[1].first}}} was diagnosed with breast cancer at 38 and your maternal aunts {{PERSON:{k[2].first}}} and {{PERSON:{k[3].first}}} had ovarian cancer. "
                f"Your grandmother lived to {{AGE:{r.randint(90, 99)}}}. Your ancestors came from ((Poland)) and ((Lithuania)).\n\nWe sent a [[BRCA1/2]] panel (sample ID {{ID:GX-{r.randint(100000, 999999)}}}) to {{ORGANIZATION:Myriad Genetics}}. [[Li-Fraumeni]] and [[Cowden]] syndromes are unlikely. The [[Gail]] score was 2.4%.\n\n"
                f"Warm regards,\n{{DOCTOR:{self.p().full}}}, MS, CGC\nP: {self.phone()}\n".replace("{ORGANIZATION:Myriad Genetics}", "((Myriad Genetics))")).replace("his sister", f"{his} sister")

    def school_form(self) -> str:
        r, p = self.r, self.p()
        return (f"MEDICATION AUTHORIZATION - SCHOOL YEAR ((2025-26))\nStudent: {{PATIENT:{p.full}}}  Grade: 4  Teacher: {{PERSON:Mrs. {self.p().last}}}  School: {{ORGANIZATION:{r.choice(['Cottonwood Elementary', 'Our Savior Lutheran School', 'P.S. 118', 'Desert Willow K-8'])}}}\nDOB: {self.dob()}\n"
                f"Medication: [[EpiPen Jr]] 0.15 mg   Allergy: [[Peanut]], [[Brazil nut]]\nParent/guardian (print): {{PERSON:{self.p().first} {p.last}}}   Cell: {self.phone()}\nBus #: ((14))   After-care contact: grandma {{PERSON:{self.p().first}}} {self.phone()}\nProvider: {{DOCTOR:{self.p().full}}}, CPNP   {self.date(None, False)}\n").replace("{PERSON:Mrs. ", "Mrs. {PERSON:")

    def voicemail(self) -> str:
        r, p = self.r, self.p()
        n = [r.randint(2, 9) for _ in range(10)]
        words = "zero one two three four five six seven eight nine".split()
        spoken = " ".join(words[i] for i in n)
        return (f"Voicemail transcript (auto)  {self.date()} 7:48 AM\nhey this is {{PATIENT:{p.first.lower()} {p.last.lower()}}} um date of birth {{DATE:{r.choice(['march', 'july', 'october'])} {_ordinal(r.randint(3, 28))} nineteen {r.choice(['fifty two', 'sixty eight', 'seventy four'])}}} calling for doctor {{DOCTOR:{self.p().last.lower()}}} "
                f"i need a refill on my {self.rx()} the pharmacy is the one on {{STREET:{r.choice(['mulberry street', 'old post road', 'tamarack boulevard'])}}} my number is {{PHONE:{spoken}}} thank you bye\n")

    def psych(self) -> str:
        r, p, k = self.r, self.p(), self.p()
        he, his = ("She", "her") if p.sex == "F" else ("He", "his")
        return (f"PSYCHIATRIC INTAKE  {self.date(None, False)}\nID/CC: {{PATIENT:{p.first}}} is a {r.randint(19, 70)} yo {r.choice(['Hispanic', 'Black', 'Korean American', 'white'])} {r.choice(['cis woman', 'man', 'veteran'])}, \"I can't sleep.\"\n"
                f"HPI: Onset after divorce from {{PERSON:{k.full}}} finalized {self.date()}. {he} lost {his} job at {{ORGANIZATION:{r.choice(_WORKS)}}}. Served in the ((Army)), ((Iraq)) ((2005-2006)). PHQ-9 [[17]], GAD-7 [[14]], [[Columbia]] low risk.\n"
                f"Past: hospitalized at {self.site()} ({self.date()}). Tried {self.rx()}, [[Wellbutrin]], [[Lamictal]]. Therapist: {{DOCTOR:{self.p().full}}}, LMFT.\nSubstance: 1 ppd [[Marlboro]], [[Jack Daniel's]] on weekends, sober from opioids since {self.date()}.\n"
                f"Legal: DUI, {{LOCATION:Yellowstone County}} ((2019)). Social: from {self.place()}, lives w/ roommate {{PERSON:{self.p().first}}} and dog [[Duke]]. Sister {{PERSON:{self.p().first}}} supportive.\nDx: MDD, r/o [[Asperger's]]. Plan: [[CBT]] w/ {{DOCTOR:{self.p().first}}}, RTC 2 wks.\n")

    def sleep(self) -> str:
        r, p = self.r, self.p()
        return (f"POLYSOMNOGRAPHY REPORT\nName: {{PATIENT:{p.last}, {p.first}}}   Study date: {self.date(None, False)}   Study ID: {{ID:PSG{r.randint(10000, 99999)}}}\nTech: {{PERSON:{self.p().full}}}, RPSGT   Interpreting MD: {{DOCTOR:{self.p().full}}}, MD, FAASM\nHt 5'9\" Wt 212 BMI 31.3 [[Epworth]] 14 Neck 17 in\n"
                f"TST 312 min, SE 74%. AHI [[38.2]], RDI 41, nadir SpO2 78%. [[Cheyne-Stokes]] not seen. PLMI 6.\nTitrated to 11 cmH2O, [[Philips]] [[DreamWear]] medium. DME: {{ORGANIZATION:Sandhills Home Medical}}, {self.phone()}.\nFollow-up with {self.dr()} on {self.date()}.\n")

    def echo(self) -> str:
        r, p = self.r, self.p()
        return (f"TRANSTHORACIC ECHOCARDIOGRAM\nPatient Name: {{PATIENT:{p.full}}}\nDate of Study: {self.date(None, False)}\nGender: {p.sex}\nAccession Number: {{ID:E{r.randint(1000000, 9999999)}}}\nSonographer: {{PERSON:{self.p().full}}} RDCS\nReferring Physician: {{DOCTOR:{self.p().last.upper()} {self.p().first.upper()}}}\n"
                f"Indication: murmur, [[Marfan]] habitus\n\nLVEF 60-65% ([[Simpson's]] biplane 61%). E/A 0.8, E/e' 9. TAPSE 2.1 cm. AVA 1.4 cm2, mean gradient 18 mmHg. [[Lambl's excrescence]]. RVSP 28 mmHg. [[Chiari network]].\n\nElectronically signed by {{DOCTOR:{self.p().full}}}, MD on {self.date(None, False)} at 4:15:22 PM\n")

    def incident(self) -> str:
        r, p = self.r, self.p()
        return (f"INCIDENT REPORT #{{ID:{r.randint(10000, 999999)}}}\nLocation: [[3 North]], Room 318-2   Date/time: {self.date(None, False)} 0315\nPerson involved: {{PATIENT:{p.full}}} (patient)\nWitness: {{PERSON:{self.p().full}}}, CNA\nDescription: Pt found on floor next to bed. Stated \"I was looking for {{PERSON:{self.p().first}}}\" (wife, deceased). [[Morse]] 75. No LOC. "
                f"MD {{DOCTOR:{self.p().last}}} notified 0322, family ({{PERSON:{self.p().full}}}, son) notified 0340 at {self.phone()}. [[Posey]] alarm on.\nCompleted by: {{DOCTOR:{self.p().full}}}, RN   Supervisor: {{PERSON:{self.p().last}}}\n")

    def sms(self) -> str:
        p = self.p()
        return (f"Hi {{PATIENT:{p.first}}}, reminder: appt w/ Dr. {{DOCTOR:{self.p().last}}} {self.date()} @ 3:45PM, {self.site()}, {{STREET:{self.r.randint(100, 9999)} {self.r.choice(_ROADS)}}}. Reply C to confirm or call {self.phone()}. Txt STOP to opt out\n")

    def triage(self) -> str:
        p = self.p()
        return (f"NURSE TRIAGE CALL\nCaller: {{PERSON:{self.p().full}}} (mom)   Child: {{PATIENT:{p.first}}}, 14 mo   Call back #: {self.phone()}   Time: 2106\nProtocol: [[Fever - 3 Months or Older]] ([[Schmitt-Thompson]])\nReason: T 103.2 rectal since this am, [[Motrin]] at 1900. Attends {{ORGANIZATION:Little Sprouts Daycare}}. Traveled to ((Mexico)), back {self.date()}.\n"
                f"Disposition: See PCP within 24 h. Appt made w/ {self.dr()} {self.date()} 0920. Caller verbalized understanding.\nTriage RN: {{DOCTOR:{self.p().first} {self.p().last}}}\n")

    def spanish(self) -> str:
        p = self.p()
        return (f"INSTRUCCIONES DE ALTA\nPaciente: {{PATIENT:{p.full}}}\nFecha de nacimiento: {self.dob()}\nFecha: {{DATE:{self.r.randint(1, 28)} de {self.r.choice(['marzo', 'junio', 'noviembre'])} de 2026}}\nSu médico: Dra. {{DOCTOR:{self.p().last}}}\nTome [[metformina]] 500 mg dos veces al día. Llame al {self.phone()} si tiene fiebre.\n")

    def trial_log(self) -> str:
        r = self.r
        rows = "\n".join(f"{{ID:{r.randint(100, 199)}-{i:03d}}}\t{{PATIENT:{self.p().first[0]}{self.p().last[0]}}}\t{self.date(None, False)}\t{r.randint(30, 80)}\t{p.sex}\t{r.choice(['Eligible', 'Screen fail: Hgb', 'Pending'])}\t{{DOCTOR:{self.p().last}}}" for i, p in enumerate([self.p() for _ in range(3)], 1))
        return (f"SCREENING LOG  Protocol [[NCT04512345]]  Site [[014]]  PI: {{DOCTOR:{self.p().full}}}, MD\nSubject\tInitials\tScreen date\tAge\tSex\tStatus\tCoordinator\n" + rows + "\n").replace("Subject\t", "Subj\t")

    def summary_90(self) -> str:
        r, p = self.r, self.p()
        he, his = ("She", "her") if p.sex == "F" else ("He", "his")
        return (f"GERIATRIC CONSULT\n{{PATIENT:{p.full}}}, age {{AGE:{r.randint(90, 103)}}}, widowed, retired from {{ORGANIZATION:{r.choice(_WORKS)}}}, born in {self.place()} in {{DATE:{r.randint(1924, 1935)}}}. {he} lives at {{ORGANIZATION:Heritage Oaks}} in {self.place()}. {he} walks with a [[Rollator]]. "
                f"{he.capitalize()} celebrated {his} {{AGE:{r.randint(90, 99)}}}th birthday with {his} son {{PERSON:{self.p().first}}} and great-granddaughter {{PERSON:{self.p().first}}}. MoCA [[19/30]], [[Clock draw]] abnormal, [[Beers]] list reviewed: stop [[Benadryl]].\n"
                f"HCPOA {{PERSON:{self.p().full}}} ({self.phone()}). Medicare {{HEALTH_PLAN:{r.randint(1, 9)}A{r.choice('CDEFGH')}{r.randint(1, 9)}K{r.choice('CDEFGH')}{r.randint(1, 9)}MN{r.randint(10, 99)}}}.\n")

    KINDS = ("ems", "fax_cover", "chat", "visit_transcript", "fmla", "statement", "icu", "eye", "dental", "anesthesia", "genetics", "school_form",
             "voicemail", "psych", "sleep", "echo", "incident", "sms", "triage", "spanish", "trial_log", "summary_90")

    def generate(self, n: int) -> list[TrickyCase]:
        return [parse(f"dev2-{self.KINDS[i % len(self.KINDS)]}-{i:04d}", self.KINDS[i % len(self.KINDS)], getattr(self, self.KINDS[i % len(self.KINDS)])())
                for i in range(n)]
