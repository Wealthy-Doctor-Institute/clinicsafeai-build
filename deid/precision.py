"""Second look at detected spans: clinical text that is never an identifier, and names that are also
ordinary words (D-43, tricky-case set in deid/synth_tricky.py).

Detectors, above all the GLiNER2 model, mark clinical text as identifiers: "Murphy" in "positive
Murphy's sign", "INR 2.3" as a licence number, "5/5 strength" as a date, "Iris coloboma" as a
patient, "normal" as a city because "Normal, IL" appears earlier. This module removes those, and
only those:

- `clinical_ranges(text)`: eponym phrases, values after a vital-sign, lab or scale label, fractions
  that a clinical word follows, diagnosis and drug codes, lot numbers, doses, G2P1. A detection is
  dropped only when it lies wholly inside one of these, so "3/4/26" next to "pain 3/4" is kept.
- `trim_name(text, start, end)`: a name stops at its first lower-case word that is not a name
  particle ("Iris coloboma" -> "Iris"; "María de la Cruz" stays whole).
- `second_look(text, spans, review)`: the capitalisation rule for names that are ordinary words
  (Will, Hope, May, Walker...). A one-word name of that kind is replaced only with evidence: a
  title, a relative word, a name label, an appositive such as "(son)", or the same person named in
  full elsewhere in the text. Without evidence a lower-case or odd-case word ("will", "wIll") is
  left as written and a capitalised one ("Iris", "Sandy") becomes a review item. Lower-case places
  and organisations need a place or employer phrase before them, and a lower-case "may" or "march"
  is not a date.

Nothing here adds an identifier the detectors did not report, and a dropped span never removes a
review item: recall-first rules elsewhere stay as they are.
"""

from __future__ import annotations

import re
from dataclasses import replace as _replace

from contracts.tables import CLINICAL_HEADERS, field_label_before, normalize_header

from .context import GIVEN_WORD_NAMES, caps_line, person_after, person_context, word_use
from .names import COMMON_WORDS, NAME_TYPES

# -- clinical text that is not an identifier ---------------------------------------------------------
# Named diseases, signs, scales and tests. A possessive form of any capitalised word followed by one
# of the clinical nouns is an eponym too ("Murphy's sign"); these are the ones used without a noun.
EPONYMS = {
    "parkinson", "alzheimer", "crohn", "hashimoto", "raynaud", "sjogren", "sjögren", "behcet", "behçet",
    "still", "felty", "heberden", "bouchard", "wilson", "bell", "huntington", "graves", "addison",
    "cushing", "hodgkin", "kawasaki", "lyme", "paget", "marfan", "reiter", "tourette", "guillain",
    "barre", "barré", "meniere", "ménière", "wegener", "takayasu", "kaposi", "gehrig", "down",
    "babinski", "kernig", "brudzinski", "apgar", "romberg", "tinel", "phalen", "finkelstein", "lachman",
    "mcmurray", "spurling", "trendelenburg", "rovsing", "chvostek", "trousseau", "hoffmann", "hoffman",
    "gower", "gowers", "valsalva", "heimlich", "kussmaul", "cheyne", "stokes", "korotkoff", "ranson",
    "gleason", "breslow", "killip", "mallampati", "braden", "centor", "glasgow", "homans", "murphy",
    "mcburney", "baker", "bartholin", "barrett", "brown-sequard", "buerger", "charcot", "colles",
    "dupuytren", "ehlers", "danlos", "epstein", "fallot", "gaucher", "hirschsprung", "horner", "kaplan",
    "klinefelter", "korsakoff", "wernicke", "legg", "perthes", "osgood", "schlatter", "peyronie",
    "pott", "prinzmetal", "tay", "sachs", "turner", "von willebrand", "willebrand", "whipple", "wolff",
    "zollinger", "ellison", "cullen", "grey turner", "virchow", "trousseau", "dressler", "kehr",
    "mcardle", "pompe", "fabry", "niemann", "pick", "lewy", "creutzfeldt", "jakob", "duchenne",
    "becker", "lou", "allen", "weber", "rinne", "schober", "patrick", "faber", "thompson", "ortolani",
    "barlow", "galeazzi", "durkan", "adson", "roos", "hawkins", "neer", "yergason", "speed", "jobe",
    "hoover", "brugada", "mobitz", "wenckebach", "kerley", "levine", "pemberton", "nikolsky", "auspitz",
    "koebner", "darier", "gottron", "janeway", "osler", "roth", "beck", "quincke", "duroziez",
    "corrigan", "austin", "flint", "graham", "steell", "carey", "coombs", "papanicolaou", "gram",
    "ziehl", "neelsen", "wright", "giemsa", "westergren", "friedewald", "cockcroft", "gault", "mdrd",
    "child", "pugh", "meld", "wells", "geneva", "perc", "curb", "chads", "vasc", "hasbled", "timi",
    "grace", "heart", "nyha", "ecog", "karnofsky", "moca", "mmse", "phq", "gad", "audit", "cage",
    "reed-sternberg", "sternberg", "hunter", "bishop", "fisher", "dawn", "rose",
}
_CLINICAL_NOUNS = (r"(?:disease|diseases|syndrome|sign|signs|palsy|cyst|point|phenomenon|test|tests|reflex|"
                   r"maneuver|manoeuvre|triad|law|criteria|score|scale|classification|lymphoma|sarcoma|tumou?r|"
                   r"ulcer|nodes?|nodules?|fracture|contracture|deformity|thyroiditis|encephalopathy|disorder|"
                   r"dementia|chorea|neuralgia|esophagus|anomaly|tetralogy|operation|procedure|incision|"
                   r"position|curve|line|lines|angle|space|layer|membrane|duct|gland|glands|canal|cell|cells|"
                   r"body|bodies|crisis|ataxia|dystrophy|arthritis|sclerosis|clinic|clinics|stain|staging|"
                   r"grade|grading|rule|rules|equation|formula|block|aneurysm|hernia|varices|ring|tremor|"
                   r"spots?|murmur|gallop|rub|pulse|respirations?|breathing|lesions?|nails?|patches|"
                   r"cholangitis|thrombophlebitis|pneumonia|anemia|anaemia|ophthalmopathy|exophthalmos)")
# Eponyms used on their own, without "disease" or "sign" after them ("Parkinson's", "Babinski").
STANDALONE_EPONYMS = {
    "parkinson", "alzheimer", "crohn", "hashimoto", "raynaud", "sjogren", "sjögren", "behcet", "behçet",
    "huntington", "graves", "addison", "cushing", "hodgkin", "paget", "marfan", "tourette", "meniere",
    "ménière", "kawasaki", "kaposi", "guillain", "barre", "barré", "babinski", "kernig", "brudzinski",
    "apgar", "romberg", "tinel", "phalen", "finkelstein", "lachman", "mcmurray", "spurling",
    "trendelenburg", "rovsing", "chvostek", "valsalva", "heimlich", "kussmaul", "korotkoff", "mallampati",
    "gleason", "breslow", "killip", "centor", "braden", "glasgow coma scale", "dupuytren", "hirschsprung",
    "klinefelter", "korsakoff", "wernicke", "peyronie", "prinzmetal", "brugada", "wenckebach", "mobitz",
    "nikolsky", "koebner", "gottron", "mcburney", "homans", "duchenne", "creutzfeldt", "gaucher", "fabry",
}
# Nouns after which any capitalised possessive is an eponym ("Murphy's sign", "Baker's cyst").
# Words such as "test" or "score" need a known eponym ("Rosa's test results" names a person).
_DISEASE_NOUNS = (r"(?:disease|syndrome|sign|signs|palsy|cyst|phenomenon|maneuver|manoeuvre|triad|reflex|point|"
                  r"lymphoma|sarcoma|ulcer|nodes?|nodules?|fracture|contracture|deformity|thyroiditis|"
                  r"encephalopathy|chorea|neuralgia|esophagus|oesophagus|anomaly|tetralogy|aneurysm|hernia|ataxia|"
                  r"dystrophy|diverticulum|ophthalmopathy|varices|tremor|spots|lines|disorder)")
_EPONYM_POSSESSIVE = re.compile(
    r"\b(?P<n>(?:Mc|Mac|O[\'’]|De|Van|Von|La|Le)?[A-Z][a-zà-ÿ]+(?:[- ](?:Mc|Mac)?[A-Z][a-zà-ÿ]+)?)(?:['’]s|s['’]|['’])(?:\s+(?P<noun>" + _CLINICAL_NOUNS + r"))?\b")
_EPONYM_PHRASE = re.compile(
    r"\b(?P<n>(?:Mc|Mac|O[\'’]|De|Van|Von|La|Le)?[A-Z][a-zà-ÿ]+(?:[- ](?:Mc|Mac)?[A-Z][a-zà-ÿ]+)?)\s+(?P<noun>" + _CLINICAL_NOUNS + r")\b")
_EPONYM_BARE = re.compile(r"\b(?P<n>(?:Mc|Mac|O[\'’]|De|Van|Von|La|Le)?[A-Z][a-zà-ÿ]+(?:[- ](?:Mc|Mac)?[A-Z][a-zà-ÿ]+)?(?: Coma Scale)?)\b")
_TITLE_BEFORE = re.compile(r"(?:\b(?:Dr|Mr|Mrs|Ms|Miss|Mx|Prof|Doctor)\.?\s*)$")

_CLINICAL_LABEL = (r"(?:(?i:blood pressure|heart rate|pulse|resp(?:iratory)? rate|O2 sats?|sats?|temp|temperature|"
                   r"INR|aPTT|PTT|HbA1c|A1c|Hgb|Hct|WBC|white count|platelets|Plt|LDL|HDL|triglycerides|eGFR|GFR|"
                   r"creatinine|BUN|HCO3|glucose|FSBG|TSH|PSA|ESR|CRP|BNP|troponin|lactate|ALT|AST|ALP|bili|"
                   r"bilirubin|albumin|BMI|QTc|LVEF|weight|height|pain|strength|power|vision|acuity|reflexes|GCS|"
                   r"Glasgow Coma Scale|score|stage|grade|NYHA(?: class)?|Apgar|Gleason|Mallampati|ECOG|PHQ-?9|"
                   r"GAD-?7|MMSE|MoCA|Wells(?: score)?|CHA2DS2-VASc|HAS-BLED|MELD|Child-Pugh|FiO2|PEEP|"
                   r"urine output|fluids at|max dose|dose|DAS-?28(?:-(?:CRP|ESR))?|HAQ(?:-DI)?|CDAI|SDAI|BASDAI|"
                   r"BASFI|ASDAS(?:-CRP)?|SLEDAI(?:-2K)?|PASI|RAPID-?3|VAS|FRAX|mRSS|ESSDAI|BVAS|WOMAC|KOOS)"
                   r"|BP|HR|RR|SpO2|SaO2|T|PT|QRS|QT|EF|K|Na|Cl|CO2|Cr|BG|TG|Hb|T4|wt|ht|Wt|Ht|MAP|CVP|UOP|"
                   r"KPS|ASA)")
# "PR" and "VA" are also state codes ("PR 89102" is a ZIP code): only their clinical forms count.
# Never a five-digit whole number: that is the shape of a ZIP code.
_NUMBER = r"(?!\d{5}(?!\.\d))\d+(?:\.\d+)?(?:\s*/\s*\d+(?:\.\d+)?)?(?:\s*-\s*\d+(?:\.\d+)?)?%?"
# Counts that reach five digits: after one of these labels a five-digit number is a lab value, not a
# ZIP code ("WBC 10200/uL, platelets 43604", QA-012).
_COUNT_LABEL = (r"(?i:WBC|white (?:blood cell )?count|white cells?|platelets?|plt|neutrophils?|ANC|lymphocytes?|"
                r"eosinophils?|monocytes?|RBC|BNP|NT-?proBNP|pro-?BNP|ferritin|D-?dimer|CK|CPK|LDH|troponin|"
                r"viral load|HIV RNA|HCV RNA|HBV DNA|CD4|IgE|IgG|AFP|hCG|beta-?hCG|lipase|amylase|"
                r"triglycerides|urine protein|colony count|CFU)")
_CLINICAL_PATTERNS = [
    re.compile(r"\b" + _COUNT_LABEL + r"\b[ \t]*(?:[:=][ \t]*|(?i:of|was|is|at|to|count)[ \t]+)?\d{4,7}(?:\.\d+)?"
               r"(?![\d-])(?:[ \t]*/[ \t]*(?:[uµ]L|mm3|mL|L|dL))?"),
    # a value right after a vital-sign, lab, scale or score label: "INR 2.3", "Strength 5/5", "pain 8/10"
    re.compile(r"\b" + _CLINICAL_LABEL + r"\b[ \t]*(?:[:=@][ \t]*|(?i:of|was|is|at|to)[ \t]+)?" + _NUMBER
               + r"(?!\s*/\s*\d)(?![\d/])(?![ \t-]*(?i:y/?o\b|yrs?\b|years?\b|-year))"),
    # fractions that a clinical word follows: "2/6 systolic murmur", "1/2 tab", "20/20 OU", "3/4 strength"
    re.compile(r"\b\d{1,2}/\d{1,2}(?![/\d])(?=[ \t]*(?i:(?:holo|early |late |mid[- ]?)?systolic|diastolic|SEM|murmur|"
               r"strength|tabs?|tablets?|caps?|capsules?|pills?|inch|in\b|cm|mm|dose|doses|OU|OD|OS|bilaterally|"
               r"of (?:a|the|an)\b|pressure injury|ulcer|pain|reflexes|in all))"),
    # diagnosis, procedure and drug codes after their label, as a list: "ICD-10 E11.9, I10, N18.3"
    re.compile(r"\b(?i:ICD(?:-?(?:9|10))?(?:-CM)?|dx codes?|diagnosis codes?)\b[ \t]*[:#]?[ \t]*"
               r"[A-TV-Z]\d[0-9A-Z](?:\.[0-9A-Z]{1,4})?(?:(?:[ \t]*[,;][ \t]*|[ \t]+(?:and|or)[ \t]+|[ \t]+)"
               r"[A-TV-Z]\d[0-9A-Z](?:\.[0-9A-Z]{1,4})?)*"),
    re.compile(r"\b(?i:CPT|HCPCS)\b[ \t]*(?:code)?[ \t]*[:#]?[ \t]*[A-Z]?\d{4,5}(?:[ \t]*[,;][ \t]*[A-Z]?\d{4,5})*"),
    re.compile(r"\b(?i:NDC)\b[ \t]*[:#]?[ \t]*\d{4,5}-\d{3,4}-\d{1,2}"),
    re.compile(r"\b(?i:LOINC)\b[ \t]*[:#]?[ \t]*\d{1,5}-\d"),
    re.compile(r"\b(?i:lot)(?:[ \t]*(?:#|no\.?|number))?[ \t]*[:#]?[ \t]*[A-Z0-9][A-Z0-9-]{2,14}\b"),
    # obstetric history, orientation, cranial nerves, doses
    re.compile(r"\bG\d{1,2}[ \t]*P\d{1,2}(?:\d{3}|[ \t]*\(\d{4}\))?\b"),
    re.compile(r"\bPR(?:[ \t]+interval)?[ \t]*[:=]?[ \t]*\d{2,3}[ \t]*ms\b"),
    re.compile(r"\bVA[ \t]*(?:OD|OS|OU)?[ \t]*[:=]?[ \t]*\d{1,2}/\d{1,3}\b"),
    re.compile(r"\b(?i:A&Ox|AOx|A&O x|AAOx)[ \t]*[1-4]\b"),
    re.compile(r"\bCN[ \t]*[IVX]+(?:[ \t]*-[ \t]*[IVX]+)?\b"),
    # repetition counts: "blood cultures x2", "x3 days", "Q2H x4" (read as licence numbers before 2026-12-09)
    re.compile(r"(?<![\w-])(?<![:#][ \t])(?<![:#])[xX][ \t]?\d{1,2}(?![\w/-])(?!\.\d)"),
    re.compile(r"\b\d+(?:\.\d+)?[ \t]*(?:mg|mcg|µg|g|kg|mL|ml|L|units?|IU|mEq|mmol|mmHg|bpm|ms|cm|mm|lb|lbs|oz)"
               r"(?:/(?:kg|h|hr|day|d|dL|L|min|m2))*\b"),
]

_PARTICLES = {"de", "la", "del", "della", "van", "der", "den", "von", "da", "di", "du", "le", "bin", "ibn", "al",
              "el", "y", "dos", "das", "do", "st", "st.", "ter", "ten", "zu", "af", "mac", "ap", "lo"}
# Names that are also ordinary words: names.COMMON_WORDS plus more given names, surnames and
# place names that clinical notes use as words.
WORD_NAMES = COMMON_WORDS | {
    "iris", "heather", "crystal", "ginger", "cliff", "glen", "daisy", "violet", "ruby", "pearl", "olive",
    "cherry", "honey", "sunny", "misty", "stormy", "spring", "rain", "ash", "birch", "oak", "aspen",
    "sterling", "royal", "marshall", "ward", "warren", "wade", "hart", "fox", "wolf", "crane", "swift",
    "lamb", "bush", "fields", "rivers", "lake", "woods", "bishop", "dean", "earl", "prince", "knight",
    "cash", "rocky", "chip", "buck", "skip", "tucker", "sawyer", "miller", "cooper", "archer", "gardner",
    "glass", "max", "august", "penny", "april", "june", "will", "mark", "bill", "hope", "faith", "grace",
    "joy", "may", "frank", "pat", "sue", "rich", "hunter", "chase", "miles", "grant", "drew", "ray", "art",
    "don", "carol", "sandy", "dawn", "eve", "summer", "holly", "amber", "brook", "gene", "jack", "bob",
    "guy", "young", "price", "king", "walker", "baker", "cook", "stone", "banks", "wells", "brown", "white",
    "green", "black", "normal", "reading", "mobile", "orange", "independence", "liberty", "mission",
    "harmony", "concord", "commerce", "enterprise", "paradise", "victory", "unity", "lily", "ivy", "rose",
}
_KIN = (r"(?:wife|husband|spouse|daughter|son|mother|mom|mum|father|dad|sister|brother|niece|nephew|aunt|"
        r"uncle|partner|fianc[eé]e?|caregiver|grandson|granddaughter|grandmother|grandma|grandfather|grandpa|"
        r"guardian|stepson|stepdaughter|stepmother|stepfather|son-in-law|daughter-in-law|friend|"
        r"neighbou?r|cousin|child|kid|baby|twin|sibling|parent)")
_TITLE_TOKENS = {"dr", "mr", "mrs", "ms", "miss", "mx", "prof", "doctor"}
_BEFORE_EVIDENCE = re.compile(
    r"(?:\b(?:Dr|Mr|Mrs|Ms|Miss|Mx|Prof|Doctor)\.?[ \t]*"
    r"|\b(?i:" + _KIN + r")s?[ \t]*[,:(]?[ \t]*(?:named[ \t]+)?"
    r"|\b(?i:name|patient|pt|guarantor|emergency contact|contact|attending|resident|pcp|caller|guardian|proxy|"
    r"signed by|referring|provider|physician|cc|from|note from|seen by|per)[ \t]*(?:name)?[ \t]*[:#][ \t]*)$")
_AFTER_EVIDENCE = re.compile(
    r"^[ \t]*,?[ \t]*\(?[ \t]*(?:the[ \t]+)?(?i:patient's|patient’s|pt's|pts|her|his|their|my|our)?[ \t]*"
    r"(?i:" + _KIN + r")\b")
_PLACE_BEFORE = re.compile(r"(?i:\b(?:lives|living|lived|resides|residing|moved|relocated|born|from|visiting|"
                           r"travel(?:l?ed)?|transferred)\b[ \t]+(?:(?:in|to|from|at|near)[ \t]+)?(?:the[ \t]+)?)$")
_EMPLOYER_BEFORE = re.compile(r"(?i:\b(?:works|worked|working|employed|employee|retired|job)[ \t]+"
                              r"(?:at|for|by|from|with)[ \t]+(?:the[ \t]+)?)$")
_TOKEN = re.compile(r"[^\W\d_][^\s,;:()]*")
_SENTENCE_VERBS = {"need", "needs", "has", "had", "was", "is", "will", "may", "seen", "reports", "says", "denies",
                   "states", "presents", "returns", "came", "comes", "arrived", "agrees", "declines", "consented"}


def clinical_ranges(text: str) -> list[tuple[int, int]]:
    """Character ranges of clinical text that is never an identifier."""
    out: list[tuple[int, int]] = []
    for m in _EPONYM_POSSESSIVE.finditer(text):
        name, noun = m.group("n").lower(), m.group("noun")
        if _TITLE_BEFORE.search(text[max(0, m.start() - 12):m.start()]):
            continue                                   # "Dr. Ng's clinic" names a person
        if (noun and (name in EPONYMS or re.fullmatch(_DISEASE_NOUNS, noun))) or (not noun and name in STANDALONE_EPONYMS):
            out.append((m.start(), m.end()))
    for m in _EPONYM_PHRASE.finditer(text):
        if m.group("n").lower() in EPONYMS and not _TITLE_BEFORE.search(text[max(0, m.start() - 12):m.start()]):
            out.append((m.start(), m.end()))           # "Hodgkin lymphoma", "Down syndrome", "Wells score"
    for m in _EPONYM_BARE.finditer(text):
        if (m.group("n").lower() in STANDALONE_EPONYMS
                and not _TITLE_BEFORE.search(text[max(0, m.start() - 12):m.start()])):
            out.append((m.start(), m.end()))           # "Babinski", "Apgar", "Glasgow Coma Scale"
    for pattern in _CLINICAL_PATTERNS:
        out += [(m.start(), m.end()) for m in pattern.finditer(text)]
    return out


def _merged(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


_LEFTOVER = re.compile(r"(?i)^(?:[\s,;.:/()&-]|\b(?:and|or|of|at|to|ms|x)\b|\b\d{1,3}\b)*$")


def inside(ranges: list[tuple[int, int]], start: int, end: int, text: str | None = None) -> bool:
    """True when [start, end) lies in clinical text: wholly inside the joined ranges, or, given the
    text, outside them only by joining words and small numbers ("Apgar 8 and 9")."""
    merged = _merged(ranges)
    if any(s <= start and end <= e for s, e in merged):
        return True
    if text is None or not any(s < end and start < e for s, e in merged):
        return False
    rest = "".join(" " if any(s <= i < e for s, e in merged) else text[i] for i in range(start, end))
    return bool(_LEFTOVER.match(rest))


def trim_name(text: str, start: int, end: int) -> tuple[int, int]:
    """Cut a capitalised name at its first lower-case word that is not a name particle."""
    value = text[start:end]
    if not any(c.isupper() for c in value) or value.isupper():
        return start, end
    for m in _TOKEN.finditer(value):
        word = m.group(0)
        if m.start() > 0 and word[0].islower() and word.lower().strip(".") not in _PARTICLES:
            cut = value[:m.start()].rstrip(" \t,;-")
            return (start, start + len(cut)) if cut else (start, end)
    return start, end


def _tokens(value: str) -> list[str]:
    return [t.strip(".,'’") for t in _TOKEN.findall(value) if t.strip(".,'’").lower() not in _TITLE_TOKENS]


def _shape(word: str) -> str:
    if word.isupper():
        return "upper"
    if word[:1].isupper() and (len(word) == 1 or word[1:] == word[1:].lower() or not word[1:].isalpha()):
        return "title"
    if word.islower():
        return "lower"
    return "odd"                                       # "wIll", "wILL"


def _known_people(text: str, spans) -> set[str]:
    """Words of full names found in this text that are not ordinary words themselves."""
    known = set()
    for s in spans:
        if s.entity in NAME_TYPES:
            words = [w.lower() for w in _tokens(text[s.start:s.end])]
            if len(words) >= 2 and any(w not in WORD_NAMES for w in words):
                known.update(words)
    return known


def _person_by_grammar(text: str, s):
    """A span the models typed as a date, a place or an organisation, or cut short, that the words around it
    show to be a person ("June Early returned", "Bill Case returned", "Chase Best returned"): the span as a
    PERSON, through the surname that follows. None when the grammar says nothing (2026-12-09)."""
    words = _tokens(text[s.start:s.end])
    if not words or words[0].lower() not in GIVEN_WORD_NAMES or len(words) > 2:
        return None
    if s.entity == "DATE" and len(words) != 1:
        return None
    end = person_after(text, s.start, s.end)
    if end is None:
        return None
    if s.entity in NAME_TYPES and end == s.end:
        return None
    return _replace(s, end=max(end, s.end), entity=s.entity if s.entity in NAME_TYPES else "PERSON")


def second_look(text: str, spans: list, review: list[dict]) -> tuple[list, list[dict]]:
    known = _known_people(text, spans)
    kept, moved = [], []
    for s in spans:
        if s.entity == "DATE" and text[s.start:s.end].strip(" .").lower() in _MONTHS:
            label = field_label_before(text[max(0, s.start - 90):s.start])
            if label:                                    # "Nurse: may", "First name: June": the label decides
                kept.append(_replace(s, entity=label))
                continue
        grammar = _person_by_grammar(text, s) if s.entity in NAME_TYPES or s.entity in (
            "DATE", "ORGANIZATION", "LOCATION", "CITY", "HOSPITAL") else None
        if grammar is not None:
            kept.append(grammar)                         # "Chase Best returned": the whole name
            continue
        value = text[s.start:s.end]
        if s.entity in ("ORGANIZATION", "HOSPITAL", "LOCATION", "CITY", *NAME_TYPES) and compound_word(value):
            continue                                     # "Faith-based", "Penny-sized", "Amber-colored": one word
        if s.entity in ("ORGANIZATION", "HOSPITAL", "LOCATION", "CITY") and len(_tokens(value)) == 1 \
                and _tokens(value)[0].lower() in GIVEN_WORD_NAMES and word_use(text, s.start, s.end):
            continue                                     # "Faith-based support", "Chase pathology results"
        if s.entity in NAME_TYPES:
            words = _tokens(value)
            # An all-capitals line loses the case signal: "PT MAY CHEN MAY NEED" -> "MAY CHEN".
            while value.isupper() and len(words) >= 3 and words[-1].lower() in (WORD_NAMES | _SENTENCE_VERBS):
                cut = value.rstrip().rfind(words[-1])
                s = _replace(s, end=s.start + len(value[:cut].rstrip(" \t,")))
                value, words = text[s.start:s.end], words[:-1]
            if len(words) == 1 and words[0].lower() in WORD_NAMES:
                before, after = text[max(0, s.start - 60):s.start], text[s.end:s.end + 60]
                titled = value.split()[0].rstrip(".").lower() in _TITLE_TOKENS
                if _PET_BEFORE.search(before):
                    continue                             # "Patient's dog Max": the dog's name
                evidence = titled or _BEFORE_EVIDENCE.search(before) or _AFTER_EVIDENCE.match(after) \
                    or field_label_before(before)
                if not evidence and person_context(text, s.start, s.end):
                    if _shape(words[0]) in ("lower", "odd") and not caps_line(text, s.start):
                        moved.append({"kind": "common_word_name", "entity": s.entity, "start": s.start, "end": s.end,
                                      "score": round(s.score, 3), "sources": sorted(s.sources)})
                    else:
                        kept.append(s)                   # "Will reports", "spoke with Will", "Will's mother"
                    continue
                if not evidence and word_use(text, s.start, s.end):
                    continue                             # "Will follow up", "Drew blood", "MAX ASSIST"
                if not (evidence or words[0].lower() in known):
                    if _shape(words[0]) in ("lower", "odd"):
                        continue                         # "will", "wIll": a word, left as written
                    moved.append({"kind": "common_word_name", "entity": s.entity, "start": s.start, "end": s.end,
                                  "score": round(s.score, 3), "sources": sorted(s.sources)})
                    continue
        elif s.entity in ("CITY", "ORGANIZATION", "HOSPITAL", "LOCATION") and any(c.isupper() for c in value):
            start, end = trim_name(text, s.start, s.end)  # "Black tarry" -> "Black"
            if compound_word(text[start:end]):
                continue                                 # "Faith-based support group" -> "Faith-based": a word
            words = _tokens(text[start:end])
            if (end, start) != (s.end, s.start) and all(w.lower() in WORD_NAMES | _EVERYDAY for w in words):
                before = text[max(0, s.start - 60):s.start]
                context = _PLACE_BEFORE if s.entity in ("CITY", "LOCATION") else _EMPLOYER_BEFORE
                if not context.search(before):
                    continue
            if (start, end) != (s.start, s.end):
                s = _replace(s, start=start, end=end)
        elif s.entity in ("CITY", "ORGANIZATION", "HOSPITAL", "LOCATION") and not any(c.isupper() for c in value) \
                and any(c.isalpha() for c in value):       # GPS coordinates have no letters and are no word
            before = text[max(0, s.start - 60):s.start]
            context = _PLACE_BEFORE if s.entity in ("CITY", "LOCATION") else _EMPLOYER_BEFORE
            if not context.search(before):
                if all(w.lower() in WORD_NAMES or w.lower() in _EVERYDAY for w in _tokens(value)):
                    continue                             # "exam normal", "deer hunter"
                moved.append({"kind": "near_miss", "entity": s.entity, "start": s.start, "end": s.end,
                              "score": round(s.score, 3), "sources": sorted(s.sources)})
                continue
        elif (s.entity == "DATE" and value.strip().islower() and value.strip() in _MONTHS
              and not _DATE_WORD_BEFORE.search(text[max(0, s.start - 30):s.start])):
            continue                                     # "she may go", "an august panel"; "in may" stays
        kept.append(s)
    return kept, review + moved


_MONTHS = {"january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
_DATE_WORD_BEFORE = re.compile(r"(?i:\b(?:in|on|since|until|till|by|from|through|thru|early|late|mid|last|next|"
                               r"this|of|before|after|during)[ \t]+(?:of[ \t]+)?)$")

# Everyday words that models have tagged as places or employers in lower-case clinical text.
_EVERYDAY = {
    "deer", "home", "clinic", "school", "work", "office", "farm", "store", "shop", "church", "gym", "hospital",
    "bank", "court", "park", "field", "station", "plant", "factory", "warehouse", "restaurant", "kitchen",
    "baker", "cook", "nurse", "driver", "teacher", "student", "worker", "hunter", "fisher", "farmer", "exam",
    "neuro", "app", "glasses", "phone", "the", "a", "an", "of", "and",
    "insurance", "insurer", "wearable", "tracker", "monitor", "watch", "device", "portal", "pharmacy", "lab",
    "laboratory", "employer", "company", "business", "agency", "government", "police", "college", "university",
    "daycare", "facility", "shelter", "hospice", "rehab", "practice", "department", "family", "friends",
    "neighbors", "neighbours", "household", "staff", "team", "registry", "billing", "records", "reception",
    "front", "desk", "provider", "payer", "plan", "medicare", "medicaid", "service", "services", "unit", "ward",
}
# A one-word name after an animal word is the animal's name ("Patient's dog Max came along").
_PET_BEFORE = re.compile(r"(?i:\b(?:dog|cat|puppy|kitten|pet|horse|pony|parrot|bird|rabbit|hamster|service animal|"
                         r"guide dog|therapy dog)s?[ \t]*,?[ \t]*(?:named[ \t]+|called[ \t]+)?[\"“']?)$")


def everyday_word(text: str, start: int, end: int, entity: str) -> bool:
    """What the second check reported is an everyday word, not an identifier: a lower-case place or
    employer word with no "lives in" or "works at" before it ("sent to insurance"), or a pet's name."""
    value = text[start:end]
    if entity in NAME_TYPES:
        return len(_tokens(value)) == 1 and bool(_PET_BEFORE.search(text[max(0, start - 60):start]))
    if entity in ("CITY", "ORGANIZATION", "HOSPITAL", "LOCATION") and value == value.lower() and any(c.isalpha() for c in value):
        context = _PLACE_BEFORE if entity in ("CITY", "LOCATION") else _EMPLOYER_BEFORE
        return (not context.search(text[max(0, start - 60):start])
                and all(w.lower() in WORD_NAMES or w.lower() in _EVERYDAY for w in _tokens(value)))
    return False


def table_label(text: str, start: int, end: int, entity: str) -> bool:
    """What a model reported is a column or row name of a clinical table, or a letterhead monogram,
    not an identifier (D-45). Column names: the whole report is one such name ("Dose", "Temp",
    "BP", "Result"; contracts.tables.CLINICAL_HEADERS). Monogram: two or three capital letters that
    are the whole text of their block ("LR" in a logo), reported as a name; initials inside a
    sentence are still asked about."""
    value = text[start:end].strip()
    if not value:
        return False
    if normalize_header(value) in CLINICAL_HEADERS and not any(ch.isdigit() for ch in value) and len(value.split()) <= 3:
        return True
    return entity in NAME_TYPES and bool(re.fullmatch(r"[A-Z]{2,3}", value)) and text.strip() == value


def compound_word(value: str) -> bool:
    """A word that is also a name, joined by a hyphen to a lower-case word: "Faith-based", "Penny-sized"."""
    head = re.match(r"[^\W\d_]+", value)
    return bool(head and head.group(0).lower() in GIVEN_WORD_NAMES | WORD_NAMES
                and re.fullmatch(r"[^\W\d_]+-[a-z][a-z-]*", value.strip()))


def used_as_word(text: str, start: int, end: int) -> bool:
    """A one-word name guess on an ordinary word that the words around it show to be used as a word ("Drew
    blood", "Will follow up", "MAX ASSIST", "Faith-based"), with no title, relative word or name label before it."""
    if compound_word(text[start:end]):
        return True
    words = _tokens(text[start:end])
    if len(words) != 1 or words[0].lower() not in WORD_NAMES:
        return False
    before = text[max(0, start - 60):start]
    if _BEFORE_EVIDENCE.search(before) or field_label_before(before) or _AFTER_EVIDENCE.match(text[end:end + 60]):
        return False
    return word_use(text, start, end)


def weak_common_word(text: str, start: int, end: int) -> bool:
    """A one-word name guess on an ordinary word (WORD_NAMES) with nothing around it that marks a person: no
    title, relative word, name label or appositive. Such a low-score guess is not worth a question."""
    value = text[start:end]
    words = _tokens(value)
    if len(words) != 1 or words[0].lower() not in WORD_NAMES:
        return False
    before, after = text[max(0, start - 60):start], text[end:end + 60]
    if _PET_BEFORE.search(before):
        return True
    titled = value.split()[0].rstrip(".").lower() in _TITLE_TOKENS
    if titled or _BEFORE_EVIDENCE.search(before) or _AFTER_EVIDENCE.match(after) or field_label_before(before):
        return False
    if word_use(text, start, end):
        return True                                      # "Drew blood", "Will follow up": not worth a question
    return not person_context(text, start, end)


# -- details that identify a person without naming them (Safe Harbor R; QA-009) ----------------------
# Found by wording, never replaced automatically: each becomes a question for the reviewer.
_DETAILS = [
    re.compile(r"(?i)\bthe only (?:known |living |surviving )?(?:patient|person|case|resident|man|woman|child|family|"
               r"survivor)\b(?:[ \t]+(?:in|of|at|from)[ \t]+(?:(?:the|this|our|his|her|their)[ \t]+)?[\w-]+)?"),
    re.compile(r"(?i)(?<=\b)(?:(?:the|a|an|is|was|as|our|his|her|their)[ \t]+)(?:(?:former|current|acting|retired|incoming|"
               r"local|town|city|county|state)[ \t]+)*"
               r"(?:mayor|governor|senator|congress(?:man|woman|person)|state representative|sheriff|police chief|"
               r"fire chief|chief of police|judge|district attorney|pastor|priest|rabbi|imam|bishop|school principal|"
               r"superintendent|head coach|news anchor|tv anchor|radio host|council(?:lor|or|man|woman| member)|"
               r"alder(?:man|woman)|ambassador|consul|ceo|celebrity|actor|actress|professional (?:athlete|"
               r"footballer|golfer|boxer)|team captain)\b(?![ \t]*:)"),
    re.compile(r"(?i)\b(?:former[ \t]+)?(?:olympic|paralympic|nobel|pulitzer|grammy|oscar|emmy|world cup|super bowl|"
               r"world champion(?:ship)?|national champion(?:ship)?)\b[^.;\n]{0,50}?(?:medal(?:l?ist)?|winner|"
               r"laureate|champion|athlete|player|competitor|finalist)\b(?:[ \t]*\((?:18|19|20)\d{2}\))?"),
    re.compile(r"(?i)\b(?:identical |fraternal |conjoined )?(?:triplet|quadruplet|quintuplet|sextuplet|conjoined twin)s?"
               r"(?:[ \t]+(?:brothers?|sisters?|siblings?))?\b"),
    re.compile(r"(?i)\b(?:was |were |is |been |appeared |featured |interviewed |reported |made )?(?:in|on) the "
               r"(?:local |national |evening )?(?:news|newspapers?|papers?|headlines|media|television|radio)\b"
               r"[^.;\n]{0,70}"),
    re.compile(r"(?i)\b(?:world|national|state|guinness)[ \t]+record(?:[ \t-]?holder)?\b[^.;\n]{0,40}"),
    re.compile(r"(?i)\b(?:voice ?print|fingerprints?|retinal? scan|iris scan|face scan|facial recognition|palm ?print)"
               r"\b(?:[ \t]+(?:enrolled|on file|recorded|registered|taken|captured|stored))"),
]


def identifying_details(text: str, taken: list[tuple[int, int]]) -> list[dict]:
    """Review items for wording that can point to one person without a name: a public office, a
    one-of-a-kind statement, a medal, a multiple birth, a news story. Text already marked is skipped."""
    out: list[dict] = []
    for pattern in _DETAILS:
        for m in pattern.finditer(text):
            start, end = m.start(), m.end()
            lead = re.match(r"(?i)(?:(?:the|a|an|is|was|as|our|his|her|their)[ \t]+)+", text[start:end])
            if lead and pattern is _DETAILS[1]:
                start += lead.end()                 # "the mayor": the question is about "mayor"
            while end > start and text[end - 1] in " \t,":
                end -= 1
            # leave out the parts other findings already cover: "the mayor of [town]" asks about "mayor"
            for a, b in sorted(taken):
                if a < end and start < b:
                    if a <= start:
                        start = min(end, b)
                    else:
                        end = a
            while end > start and not text[end - 1].isalnum() and text[end - 1] != ")":
                end -= 1
            while start < end and not text[start].isalnum():
                start += 1
            tail = re.search(r"(?i)[ \t]+(?:of|in|at|for|from|the|a|an|and|with|after|his|her)$", text[start:end])
            if tail:
                end = start + tail.start()
            if end - start < 4 or any(a < end and start < b for a, b in taken):
                continue
            out.append({"kind": "near_miss", "entity": "ID", "start": start, "end": end, "score": 0.2,
                        "sources": ["rules"]})
            taken = taken + [(start, end)]
    return out

