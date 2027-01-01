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
from bisect import bisect_right
from dataclasses import replace as _replace

from contracts.tables import CLINICAL_HEADERS, field_label_before, normalize_header

from .context import GIVEN_WORD_NAMES, caps_line, person_after, person_context, sentence_start, word_use
from .eponyms import DIAGNOSED_BEFORE, EPONYMS, SIGNS, STANDALONE, doubtful_eponyms, eponym_ranges, own_noun
from .misread import mended
from .names import COMMON_WORDS, NAME_TYPES
from .rule_runner import Rules

# -- clinical text that is not an identifier ---------------------------------------------------------
# Named diseases, signs, scales and tests (deid/eponyms.py). A possessive form of any capitalised word
# followed by one of the clinical nouns is an eponym too ("Murphy's sign").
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
# After a name of the list, nouns that a person with that surname can have too: "Allen's test results", "Wilson
# pneumonia", "Murphy clinic".
_SHARED_NOUNS = re.compile(r"(?i)(?:clinics?|procedure|operation|incision|position|lesions?|nails?|rub|pulse|patches|block|lines?|cells?|body|bodies|space|layer|ring|ulcer|fracture|"
                           r"hernia|aneurysm|arthritis|pneumonia|an[a]?emia|disorder|staging|spots?|cholangitis)$")
_RESULTS_AFTER = re.compile(r"(?i)[ \t]+(?:results?|came|back|scores?|is|was|on \d)\b")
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
                   r"KPS|ASA|Apgars)")
# "PR" and "VA" are also state codes ("PR 89102" is a ZIP code): only their clinical forms count.
# Never a five-digit whole number: that is the shape of a ZIP code.
_NUMBER = r"(?!\d{5}(?!\.\d))\d+(?:\.\d+)?(?:[ \t]*-[ \t]*\d+(?:\.\d+)?(?![\d/-]))?%?"      # a range stays on its line
# Two numbers with a slash are a measurement only after a label that is written so, and with an end such a scale
# has: "PT 3/14", "INR 3/14 was 2.3" and "Hgb 3/14" hold a date (2026-12-22).
_RATIO_LABEL = (r"(?:(?i:blood pressure|pain|strength|power|motor|vision|acuity|reflexes|GCS|Glasgow Coma Scale|score|scale|"
                r"Apgar|Gleason|DAS-?28|VAS|FiO2|weight|height|dose|max dose|stage|grade|bp)|MAP|VA)")
_RATIO = (r"(?:\d{2,3}(?:\.\d+)?[ \t]*/[ \t]*\d{2,3}(?![\d/])|\d{1,2}(?:\.\d+)?[ \t]*/[ \t]*(?:[2-6]|10|12|15|18|20|24|27|28|30|56|60|100)(?![\d/]))"
          r"(?:[ \t]*-[ \t]*\d+(?:[ \t]*/[ \t]*\d+)?(?![\d/-]))?")
# Counts that reach five digits: after one of these labels a five-digit number is a lab value, not a
# ZIP code ("WBC 10200/uL, platelets 43604", QA-012).
_COUNT_LABEL = (r"(?i:WBC|white (?:blood cell )?count|white cells?|platelets?|plt|neutrophils?|ANC|lymphocytes?|"
                r"eosinophils?|monocytes?|RBC|BNP|NT-?proBNP|pro-?BNP|ferritin|D-?dimer|CK|CPK|LDH|troponin|"
                r"viral load|HIV RNA|HCV RNA|HBV DNA|CD4|IgE|IgG|AFP|hCG|beta-?hCG|lipase|amylase|"
                r"triglycerides|urine protein|colony count|CFU)")
_CLINICAL_PATTERNS = [
    re.compile(r"\b(?i:icd(?:-?(?:9|10|11))?(?:-cm)?|dx|diagnosis)(?i:[ \t]+codes?)?[ \t]*[:#]?[ \t]*[A-TV-Z]\d[\dA-Z](?:\.?[\dA-Z]{1,4})?\b"),      # "ICD-10 code M17110"
    re.compile(r"\b" + _COUNT_LABEL + r"\b[ \t]*(?:[:=][ \t]*|(?i:of|was|is|at|to|count)[ \t]+)?\d{4,7}(?:\.\d+)?"
               r"(?![\d-])(?:[ \t]*/[ \t]*(?:[uµ]L|mm3|mL|L|dL))?"),
    # a value right after a vital-sign, lab, scale or score label: "INR 2.3", "Strength 5/5", "pain 8/10"
    re.compile(r"\b" + _CLINICAL_LABEL + r"\b[ \t]*(?:[:=@][ \t]*|(?i:of|was|is|at|to)[ \t]+)?" + _NUMBER
               + r"(?!\s*/\s*\d)(?![\d/])(?![ \t-]*(?i:y/?o\b|yrs?\b|years?\b|-year))"),
    re.compile(r"\b" + _RATIO_LABEL + r"\b[ \t]*(?:[:=@][ \t]*|(?i:of|was|is|at)[ \t]+)?" + _RATIO),
    # fractions that a clinical word follows: "2/6 systolic murmur", "1/2 tab", "20/20 OU", "3/4 strength"
    re.compile(r"(?<![Oo]n )(?<![Ss]een )(?<![Ss]ince )(?<![Uu]ntil )(?<![Dd]ated )(?<![Bb]y )\b\d{1,2}/\d{1,2}(?![/\d])(?=[ \t]*(?i:(?:holo|early |late |mid[- ]?)?systolic|diastolic|SEM|murmur|"
               r"strength|tabs?|tablets?|caps?|capsules?|pills?|inch|in\b(?![ \t]+[a-zA-Z])|cm|mm|dose|doses|OU|OD|OS|bilaterally|"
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
    # scales with a Roman numeral, a letter or a fraction: "ASA III", "Clark level III", "Child-Pugh B", "NIHSS 4"
    re.compile(r"\b(?i:ASA|NYHA|CCS|Mallampati|Clark|Bethesda|Bosniak|Killip|Child-Pugh|Forrest|stage|grade|type|class|level|category|"
               r"BI-?RADS|PI-?RADS|LI-?RADS|TI-?RADS|Lung-?RADS|Fitzpatrick|Tanner|Hinchey|Mayo)(?:[ \t]+(?i:class|stage|grade|level|type|category))?"
               r"[ \t]*:?[ \t]*(?:[IVX]{1,4}|[0-6])[A-Da-d]?\b(?![/-]\d)"),
    re.compile(r"\b(?i:Child-Pugh)[ \t]+(?:class[ \t]+)?[ABC]\b"),
    re.compile(r"\b(?:NIHSS|SOFA|qSOFA|APACHE(?:[ \t]II)?|CIWA(?:-Ar)?|COWS|RASS|CAM-ICU|ESI|DASH|QuickDASH|TUG|LEFS|ODI|NDI|PSFS|KOOS|HOOS|"
               r"MMT|FIM|SPPB|BIMS|SLUMS|C-SSRS|EPDS|AUDIT(?:-C)?|MDQ|PCL-5|ACE|ISI|ESS|AHI|FEV1|FVC|DLCO|TLC|PAP|PSV|EDV|AVA|CTR|"
               r"MELD(?:-Na)?|GFR|ANC|ALC|MIC|SUV(?:max)?|PSI|CURB-?65|HEART|TIMI|CHADS2|ASCVD|VAS|NPRS|LACE|DRG|HOSPITAL|"
               r"Karnofsky|Tinetti|Barthel|Epworth|Oncotype(?:[ \t]DX)?)(?:[ \t]+(?i:score))?"
               r"[ \t]*(?:[:=<>][ \t]*|(?i:of|was|is)[ \t]+)?[<>+-]?\d{1,3}(?:\.\d+)?(?![\d/-])"),
    # scales that are surnames too: only a value the scale has, never an age ("Katz 67F", "Bishop, 82")
    re.compile(r"\b(?:(?:Katz|Lawton|mRS|Rankin)(?:[ \t]+(?i:score|index|scale))?[ \t]*[:=]?[ \t]*[0-8]|Bishop(?:[ \t]+(?i:score))?[ \t]*[:=]?[ \t]*(?:1[0-3]|\d)|(?:Norton|Braden)(?:[ \t]+(?i:score|scale))?[ \t]*[:=]?[ \t]*(?:1\d|2[0-3]|[5-9])|"
               r"(?:Berg|Ballard)(?:[ \t]+(?i:score|scale))?[ \t]*[:=]?[ \t]*(?:[1-4]?\d|5[0-6])|Morse(?:[ \t]+(?i:fall[ \t]+)?(?i:score|scale))?[ \t]*[:=]?[ \t]*(?:\d{1,2}|1[0-2]\d))"
               r"(?![\d/+-]|\.\d|[ \t]?(?:[MF]\b|yo\b|y/o|y\.o|years?|yrs?|M,|F,))"),
    re.compile(r"\bCA[ \t]?-?(?:19-9|125|15-3|27[.-]29|72-4)\b(?:[ \t]*[:=]?[ \t]*[<>]?\d{1,5}(?:\.\d+)?)?"),
    # tumour stages, levels of the spine, days after an operation or a birth: "pT1cN0", "L4-5", "POD1", "PPD 1"
    re.compile(r"\b[cpyr]{0,2}T(?:is|[0-4X])[a-d]?(?:\([a-z]{1,3}\))?[ \t]?N[0-3X][a-c]?(?:\([a-z0-9+-]{1,4}\))?(?:[ \t]?M[01X][a-c]?)?\b"),
    re.compile(r"(?<![\w#:-])(?<![#:][ \t])[CTLS]\d{1,2}(?:[ \t]?[-/][ \t]?[CTLS]?\d{1,2})?(?![\w.])(?!-\d)"),
    re.compile(r"\b(?:POD|PPD|HD|DOL|LOS|EGA|GA)[ \t]?#?[ \t]?\d{1,3}\b(?![/-]\d)"),
    # suture sizes, strengths in two parts, oxygen flow: "2-0 Vicryl", "Norco 5/325", "O2 2L NC"
    re.compile(r"(?<![\w/-])\d{1,2}-0(?=[ \t]+[A-Z][a-z]+)|(?<![\d/-])\d{1,3}(?:\.\d)?[/-](?:325|500|650|12\.5)(?![\d/-])(?=[ \t]*(?:mg|tab|cap|q\d|po\b|PO\b|prn|,|;|\.|\n|$))"),
    re.compile(r"\b(?:O2|SpO2|FiO2|CO2|T3|T4|B12|D3|K2|P2Y12|HER2|CD\d{1,3}|Ki-67|p16|p53|H1N1|A1|G6PD)\b"),
    # billing codes in a list of charges, trial registry numbers, fluids: "level 3  99213  $ 236", "NCT04512345", "LR 1800"
    re.compile(r"(?<![\d-])(?<![A-Z]{2}[ ])\b\d{5}(?=[ \t]*(?:\$|x[ ]?\d\b))|(?i:\b(?:level[ ]\d|procedure code|visit code|cpt|hcpcs)\b)[ \t:,#|-]{0,6}\b\d{5}\b(?!-\d{4})"),
    re.compile(r"(?<![\d/])\d{1,2}(?:\.\d)?/\d{1,3}%?/[-+]?\d(?![\d/])"),                            # cervix "4/80/-2"
    re.compile(r"\b(?:BRCA[12](?:/2)?|PALB2|MLH1|MSH[26]|PMS2|KRAS|NRAS|BRAF|EGFR|TP53|CHEK2|HLA-[A-Z]\d{1,2}|BRCA)\b[+-]?|\bKerley[ ][A-C]\b(?:[ ]lines?|(?!,[ ]\d))"),
    re.compile(r"\b[CTLS]\d{1,2}[-/][CTLS]?\d{1,2}(?=[ \t]+(?:disc|foraminal|central|level|facet|stenosis|fusion|laminectomy|radiculopathy|spondyl|herniation|bulge|decompression|nerve|microdisc|left|right|mild|moderate|severe))"),
    re.compile(r"\b(?:Boston[ ](?:Bowel[ ]Prep(?:aration)?|Naming)|Houston[ ]valves?|Columbia[ ]Suicide)\b|\b(?:Mac|Miller)[ ][0-4]\b|\b(?:AJCC|FIGO)[ ]\d{1,4}\b|\b(?:[AP]?ROM|ABI)[ ]\d{1,3}(?:\.\d+)?(?:-\d{1,3})?\b(?!/\d)"),
    re.compile(r"\b99[2-4]\d{2}\b(?=[ \t|,]*(?i:office|visit|consult|est\b|new\b|level|inpatient|preventive|subsequent|initial))|\b[AEGJKLQ]\d{4}\b(?=[ ]?x[ ]?\d)"),        # a visit code
    re.compile(r"(?<![a-z.][ ])\bFriedman[ ](?i:tongue|stage|position|class)[ ](?:[1-4]|I{1,3}|IV)\b|(?<![a-z.][ ])\bBrodsky[ ](?:(?i:grade|size)[ ][0-4]\+?|[0-4]\+)(?![\w/])|\bPLMI[ ]\d{1,3}\b|\bFHT[ ]\d{2,3}s?\b"),
    re.compile(r"\b(?:NRG|SWOG|ECOG|RTOG|NSABP|CALGB|KEYNOTE|CheckMate)[- ][A-Z]{0,2}\d{2,5}\b"),                                            # the trial of a study group
    re.compile(r"\bD5[ ]?(?:W|NS|LR|1/[24][ ]?NS)\b(?:[ ]?(?:@|at)[ ]?\d{2,3}\b)?"),
    re.compile(r"\bHolter\b(?=[ ]?:[ ]?(?:\d|NSR|AF|PVC|SVT|(?i:no(?![ -]show)|sinus|neg|rare|normal)\b))"),
    re.compile(r"\bNCT\d{8}\b|\bD\d{1,3}/\d{1,3}\b|\b[Dd]ay[ ]\d{1,2}/(?:3|5|7|10|14|21|28|42)\b"),                                   # day 4 of 14
    re.compile(r"\b(?:LR|NS|EBL|UOP|IVF|PRBCs?|FFP|D5W|crystalloid|albumin|urine|intake|output|AHI|RDI|TST|CI|SVR|PVR)[ \t]*:?[ \t]*\d{1,4}(?:\.\d)?(?![\d/-])"),
    re.compile(r"\bTOF[ \t]*:?[ \t]*[0-4]/4\b"),
    re.compile(r"(?<![\d.])[67]\.\d{1,2}(?:/\d{1,3}){2,4}(?![\d/])"),                       # an arterial blood gas
    # a time of day in four digits: "at 0900", "ETA 1800", "0700-1500"
    re.compile(r"(?i)(?:\b(?:at|eta|etd|until|till|time)[ \t]*:?[ \t]*|@[ \t]*)(?:[01]\d|2[0-3])[0-5]\d(?![\d-])(?:[ \t]?(?:h|hrs?|hours)\b)?"),
    # repetition counts: "blood cultures x2", "x3 days", "Q2H x4" (read as licence numbers before 2026-12-09)
    re.compile(r"(?<![\w-])(?<![:#][ \t])(?<![:#])[xX][ \t]?\d{1,2}(?![\w/-])(?!\.\d)"),
    re.compile(r"\b(?!\d{5,}[ \t]*(?:g|kg|L|ms|cm|mm|lbs?|oz)\b)\d+(?:\.\d+)?[ \t]*(?:mg|mcg|µg|g|kg|mL|ml|L(?![ \t]+(?!of\b|over\b|bolus|in\b|via\b|per\b|by\b|on\b|nasal|fluid|saline|removed|out\b)[a-z])|units?|IU|mEq|mmol|mmHg|bpm|ms|cm|mm|lb|lbs|oz)"
               r"(?:/(?:kg|h|hr|day|d|dL|L|min|m2))*\b"),
]
_CLINICAL_RULES = Rules(p.pattern for p in _CLINICAL_PATTERNS)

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
_EMPLOYER_BEFORE = re.compile(r"(?i:\b(?:works?|worked|working|employed|employee|retired|job|shift|boss|absence|unloading)[ \t]+"
                              r"(?:at|for|by|from|with)[ \t]+(?:the[ \t]+)?)$")
_TOKEN = re.compile(r"[^\W\d_][^\s,;:()]*")
_SENTENCE_VERBS = {"need", "needs", "has", "had", "was", "is", "will", "may", "seen", "reports", "says", "denies",
                   "states", "presents", "returns", "came", "comes", "arrived", "agrees", "declines", "consented"}

# Short measurements can look like dates and licence numbers. Require units or metric language,
# not just a decimal point or a leading P. Never exempt a labelled identifier.
_IDENTIFIER_BEFORE = re.compile(
    r"(?i)\b(?:mrn|record|id|licen[cs]e|lic\.?|certificate|account|dob|date(?: of birth)?|born|serial|"
    r"device|employer|company|organization|city|address|member|code|username|initials)"
    r"(?:[ \t]+(?:number|no\.?|id))?[ \t]*[:=#-]?[ \t]*$")
_METRIC = re.compile(r"(?i)\b(?:latency|percentile|duration|runtime|response time|throughput|error|timing|speed|delay)\b")
_SECONDS = re.compile(r"\d{1,4}\.\d{1,6}[ \t]*(?:s|secs?|seconds?|ms|milliseconds?)\b")

# A vocabulary alone is insufficient: Rust is a surname, GitHub can be an employer, and S3
# can be an ID. Look for another tool separated by list punctuation, or an explicit use.
_TOOL = (r"(?:Python|Rust|JavaScript|TypeScript|Java|SQL|C\+\+|GitHub(?: Actions)?|Git|Docker|AWS|"
         r"Bedrock|S3|Databricks|Spark|MLflow|FastAPI|REST APIs?|SQLite|BigQuery|NetSuite|PyTorch|CUDA|"
         r"Polars|CatBoost|Pandas|NumPy|TensorFlow|Kubernetes|PostgreSQL|Go|Tauri|MuJoCo|LeRobot SO-101|"
         r"Gemini Live|OpenAI API)")
_TOOL_NAME = re.compile(_TOOL)
_PEER_BEFORE = re.compile(r"(?<!\w)" + _TOOL + r"\s*\)?\s*[,/(]\s*$")
_PEER_AFTER = re.compile(r"^\s*\)?\s*[,/(]\s*" + _TOOL + r"(?!\w)")
_USE_BEFORE = re.compile(r"(?i)\b(?:using|trained|installed|deployed|implemented in|written in|built with|"
                         r"programming languages|languages|tools|skills|tech stack|frameworks)\s*:?\s+$")
_USE_AFTER = re.compile(r"^\s+(?:queries|pulls|(?:release )?pipelines?|deployments?|scripts?|packages?|libraries|"
                        r"models?|APIs?|tests?|workflows?|jobs|clusters?|tracking|SDK|CLI)\b")
_DATA_WITH = re.compile(r"(?i)\b(?:processed|parsed|queried|transformed|aggregated|indexed|trained)\b"
                        r"(?:[^.;\n]|\.(?=\d)){0,55} with $")
_PROJECT_TITLE = re.compile(r"(?m)^[A-Z][a-z0-9]+[A-Z][\w-]{1,40}(?=:[ \t]+[^\n]{1,150}\n"
                            + _TOOL + r"[ \t]*,[ \t]*" + _TOOL + r"(?!\w))")
_ROLE = re.compile(r"(?i)\b(?:engineer|analyst|developer|scientist|intern|manager|specialist|architect),[ \t]+$")
_UNIVERSITY = re.compile(r"\b(?:University|College|Institute) of[ \t]+$")
_DEGREE = re.compile(r"\b(?:Bachelor|Master|Doctor) of [\w &-]{1,65}\($")
_SUBJECTS = re.compile(r"(?:CS|Math|Statistics|Engineering|Business|Finance|Economics|Computer Science)"
                       r" [+/&] (?:CS|Math|Statistics|Engineering|Business|Finance|Economics|Computer Science)")


def contextual_span(text: str, start: int, end: int, entity: str) -> tuple[int, str] | None:
    """Apply the same local context at detection, verification and download, including partial model hits.
    Return the start and category to use, or None only for a supported non-identifying use."""
    if entity == "DOCTOR":
        prefix = text[max(0, start - 90):start]
        if field_label_before(prefix) == "PERSON" and re.search(r"[:=]\s*$", prefix):
            return start, "PERSON"
    if entity not in ("DATE", "LICENSE", "ID", "PERSON", "CITY", "LOCATION", "ORGANIZATION"):
        return start, entity
    before, after = text[max(0, start - 90):start], text[end:end + 90]
    value = text[start:end]
    if entity == "LICENSE" and re.search(r"(?i)\b(?:DNI|national id(?:entification)?)(?: number)?\s*[:=#]\s*$", before):
        return start, "ID"
    if entity in ("LOCATION", "CITY", "ORGANIZATION") and (m := _UNIVERSITY.search(before)):
        return start - len(m.group()), "ORGANIZATION"
    if (_IDENTIFIER_BEFORE.search(before) or _BEFORE_EVIDENCE.search(before) or _EMPLOYER_BEFORE.search(before)
            or (entity in ("CITY", "LOCATION") and _PLACE_BEFORE.search(before)) or field_label_before(before)):
        return start, entity
    if entity == "DATE" and not re.search(r"[\w./-]$", before):
        measurement = _SECONDS.match(text, start)
        if measurement and end <= measurement.end():
            return None
    if entity in ("LICENSE", "ID") and re.fullmatch(r"[pP]\d{1,2}", value):
        if _METRIC.search(before[-30:]) or _METRIC.match(after.lstrip()):
            return None
    if entity in ("CITY", "LOCATION"):
        if value == "Remote" and re.match(r",\s*(?:United States|Canada|USA|US|UK)\b", after):
            return None
        if ((value == "United" and re.match(r"\s+States\b", after))
                or (value == "States" and re.search(r"\bUnited\s+$", before))
                or value == "United States"):
            return None
    if entity in ("PERSON", "ORGANIZATION") and value in ("Claude", "Claude Code"):
        if (value == "Claude Code" or re.match(r"\s+Code\b", after)) and re.search(
                r"(?i)\b(?:using|via|run|used|installed|(?:checks|rules|tests|scripts|code|built|developed) (?:for|with|in))\s+$",
                before):
            return None
    if entity in ("ORGANIZATION", "CITY", "LOCATION") or (entity == "LICENSE" and value == "S3"):
        if value == "CI" and (re.search(r"(?i)\b(?:set up|tested in|in|configure|configured|run in)\s+$", before)
                              or re.match(r"(?:/CD|\s+(?:pipeline|jobs?|builds?|tests?))\b", after)):
            return None
        if value == "RAG pipeline" or (value == "RAG" and re.match(r"\s+(?:pipeline|system|model)\b", after)):
            return None
        if value == "GitHub" and re.match(r"\s+Actions\b", after):
            return None
        if value == "OpenAI" and re.match(r"\s+API\b", after):
            return None
        if _DEGREE.search(before) and after.startswith(")") and _SUBJECTS.fullmatch(value):
            return None
        if _TOOL_NAME.fullmatch(value) and (_PEER_BEFORE.search(before) or _PEER_AFTER.match(after)
                                            or _USE_BEFORE.search(before) or _USE_AFTER.match(after)
                                            or _DATA_WITH.search(before)):
            return None
    return start, entity


def _project_or_award(text: str, start: int, end: int) -> bool:
    """A named project with a tool list, or a competition with a result, can identify its author."""
    before = text[max(0, start - 200):start].split("\n")[-1]
    after = text[end:end + 180]
    if re.search(r"(?i)\b(?:awards|honou?rs):", before):
        return bool(re.match(r"(?i)^[ \t]*(?:\(|winner\b|finalist\b|\d+(?:st|nd|rd|th)\b)", after))
    if not before.strip() and after.startswith(":"):
        _, _, tools = after.partition("\n")
        first = _TOOL_NAME.match(tools)
        return bool(first and _PEER_AFTER.match(tools[first.end():]))
    return False


_FULL_DATE = re.compile(r"(?<![\w/.-])(?:\d{1,2}([/.-])\d{1,2}\1(?:19|20)\d{2}|(?:19|20)\d{2}-\d{2}-\d{2})(?![\w/-])")


# The whole a scale is a part of. A fraction with another one is a date: "Berg 3/12".
SCALE_TOTALS = {name: frozenset(int(n) for n in totals.split()) for name, totals in (row.split(": ") for row in """
mmt: 5
sppb: 12
bims: 15
slums: 30
mmse: 30
moca: 30
fim: 7 126
berg: 56
tinetti: 12 16 28
barthel: 20 100
katz: 6
lawton: 8
rankin: 6
bishop: 13
nihss: 42
braden: 23
koos: 100
ishihara: 8 10 12 13 14 15 16 24 38
naming: 3 5 15 30 60
epworth: 24
phq-9: 27
phq9: 27
gad-7: 21
gad7: 21
""".strip().splitlines())}
_SCALE_FRACTION = re.compile(r"(?i:\b(?P<scale>" + "|".join(SCALE_TOTALS) + r")\b(?:[ \t]+(?:score|plates))?[ \t]*(?:[:=][ \t]*|(?:of|was|is)[ \t]+)?)(?P<part>\d{1,3})/(?P<whole>\d{1,3})(?![\d/])")
_ANOTHER_SCORE = re.compile(r"[ \t]*[:,]?[ \t]+\d{1,3}\b(?![ \t]*(?:days?|weeks?|wks?|months?|mos?|min|yo|%))")


def score_of(scale: str, part: int, whole: int, after: str) -> bool | None:
    """Whether `part/whole` right after the name of a scale is its score. None when it can be the day the scale
    was taken too: the whole fits, it is a day of a month, and another score follows ("Epworth 6/24 9")."""
    if whole not in SCALE_TOTALS[scale.lower()] or part > whole:
        return False
    return None if whole >= 12 and 1 <= part <= 12 and whole <= 31 and _ANOTHER_SCORE.match(after) else True


def _scores(text: str, certain: bool) -> list[tuple[int, int]]:
    return [m.span() for m in _SCALE_FRACTION.finditer(text)
            if score_of(m.group("scale"), int(m.group("part")), int(m.group("whole")), text[m.end():m.end() + 16]) is (True if certain else None)]


def clinical_ranges(text: str) -> list[tuple[int, int]]:
    """Character ranges proven to be clinical text, never an identifier."""
    out = [(a, b) for a, b, proven in _named_after(text) if proven]
    out += _scores(text, certain=True)                 # "Berg 48/56", never "Berg 3/12 48/56"
    out += eponym_ranges(text)                         # "Hickman line", "Calot's triangle", "Neer positive"
    out += [m.span() for _, m in _CLINICAL_RULES.matches(text)]
    return Ranges(_outside_dates(text, out))


def doubtful_ranges(text: str) -> list[tuple[int, int]]:
    """Character ranges that read like clinical text and may hold a name all the same: what a model finds in
    one is asked about ("Addison noted", "Henderson's ulcer", "Hartmann seen")."""
    return Ranges([(a, b) for a, b, proven in _named_after(text) if not proven] + doubtful_eponyms(text) + _scores(text, certain=False))


def _named_after(text: str) -> list[tuple[int, int, bool]]:
    """(start, end, proven) of the names that diseases, signs and scores have (D-43): "Murphy's sign", "Down
    syndrome", "Glasgow Coma Scale"."""
    out: list[tuple[int, int, bool]] = []

    def person(m: re.Match) -> bool:                   # "Dr. Ng's clinic" names a person
        return _TITLE_BEFORE.search(text[max(0, m.start() - 12):m.start()]) is not None

    for m in _EPONYM_POSSESSIVE.finditer(text):
        name, noun = m.group("n").lower(), m.group("noun")
        if person(m):
            continue
        if noun and name in EPONYMS:
            shared = _SHARED_NOUNS.match(noun) and name not in _DISEASES and not own_noun(name, noun) or noun.lower().startswith("test") and _RESULTS_AFTER.match(text, m.end())
            out.append((m.start(), m.end(), not shared))
        elif noun and re.fullmatch(_DISEASE_NOUNS, noun):
            out.append((m.start(), m.end(), False))    # "Osterman's disease", "Henderson's ulcer"
        elif not noun and name in STANDALONE_EPONYMS:
            told = DIAGNOSED_BEFORE.search(text[max(0, m.start() - 40):m.start()]) and _NOTHING_OWNED.match(text, m.end())
            out.append((m.start(), m.end(), name in _DISEASES or told is not None))      # never "with Addison's mother"
    for m in _EPONYM_PHRASE.finditer(text):
        if m.group("n").lower() in EPONYMS and not person(m):
            name = m.group("n").lower()
            shared = _SHARED_NOUNS.match(m.group("noun")) and name not in _DISEASES and not own_noun(name, m.group("noun"))
            out.append((m.start(), m.end(), not shared))
    for m in _EPONYM_BARE.finditer(text):
        name = m.group("n").lower()
        if name in STANDALONE_EPONYMS and not person(m):
            # "Babinski", "Glasgow Coma Scale"; "Graves", "Addison", "Braden" and "Huntington" are names and towns too
            before = text[max(0, m.start() - 90):m.start()]
            acts = person_context(text, m.start(), m.end()) or _DONE_BY.search(before[-20:]) or field_label_before(before)
            out.append((m.start(), m.end(), (name in _DISEASES or name in STANDALONE) and not acts or name in _SCORED and _SCORED_AFTER.match(text, m.end()) is not None
                        or name in SIGNS and _FOUND_AFTER.match(text, m.end()) is not None))
    return out


# "Seen by Hashimoto", "Per Parkinson, continue", "PCP: Parkinson": a disease does nothing and fills no role.
_DONE_BY = re.compile(r"(?i)\b(?:seen|signed|performed|read|reviewed|called|ordered|written|dictated|referred|examined|evaluated|cleared|assisted) by[ ]$")
# Known by their name alone and hardly a name of anybody in a chart.
_DISEASES = frozenset("""
parkinson alzheimer crohn hashimoto raynaud sjogren sjögren behcet behçet tourette meniere ménière guillain barré babinski kernig brudzinski apgar tinel trendelenburg rovsing chvostek
valsalva heimlich kussmaul korotkoff mallampati dupuytren hirschsprung klinefelter korsakoff wernicke peyronie prinzmetal wenckebach mobitz nikolsky koebner gottron creutzfeldt
""".split()) | {"glasgow coma scale"}
_NOTHING_OWNED = re.compile(r"[ \t]*(?:[.,;:)\n\t|/]|$|(?:and|or|on|with|w/|since|s/p|c/b|but|for|in|by|is|was|vs|who|which|dx|diagnosed|considered|suspected|excluded|confirmed|controlled|treated|flare)\b)")
_SCORED = frozenset("apgar gleason killip centor breslow".split())
_SCORED_AFTER = re.compile(r"(?i)[ \t]*(?:score|scale|class|grade)?[ \t]*[:=]?[ \t]*(?:[IV]{1,3}\b|\d{1,2}(?:[.]\d+)?(?:[ \t]?\+[ \t]?\d|/\d{1,2})?(?![\w/-])(?![ \t]?(?:[MF]\b|yo\b|y/o|years?|yrs?)))")
_FOUND_AFTER = re.compile(r"(?i)[ \t]*:?[ \t]*(?:test[ \t]+)?(?:is[ \t]+)?(?:positive\b|negative\b|pos\b|neg\b|\+|\(?-\)?(?=[\s.,;]|$)|nl\b|wnl\b|equivocal\b|lateraliz\w+|(?:down|up)going\b|absent\b|present\b)")


def _outside_dates(text: str, out: list[tuple[int, int]]) -> list[tuple[int, int]]:
    # No measurement reaches into a date written in full ("ECOG 1 - 2024-05-06").
    dates = [m.span() for m in _FULL_DATE.finditer(text)]
    ends = [end for _, end in dates]

    def free(a: int, b: int) -> bool:
        after = bisect_right(ends, a)                  # the first date that ends behind the start
        return after == len(dates) or dates[after][0] >= b

    return [r for r in out if free(*r)] if dates else out


class Ranges(list):
    """Ranges of one text that are not changed once made: `inside` joins them once and not at every question."""

    joined: tuple[list[tuple[int, int]], list[int]] | None = None


def _joined(ranges: list[tuple[int, int]]) -> tuple[list[tuple[int, int]], list[int]]:
    """The joined ranges in order and their ends."""
    known = getattr(ranges, "joined", None)
    if known is None:
        merged = _merged(ranges)
        known = merged, [e for _, e in merged]
        if isinstance(ranges, Ranges):
            ranges.joined = known
    return known


def _merged(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for s, e in sorted(ranges):
        if out and s <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return [(s, e) for s, e in out]


_LEFTOVER = re.compile(r"(?i)^(?:[\s,;.:/()&+-]|\b(?:and|or|of|at|to|ms|x)\b|\b\d{1,3}\b|(?-i:\b(?:OD|OS|OU|RUE|LUE|RLE|LLE|[LR])\b))*$")


def inside(ranges: list[tuple[int, int]], start: int, end: int, text: str | None = None) -> bool:
    """True when [start, end) lies in clinical text: wholly inside the joined ranges, or, given the
    text, outside them only by joining words and small numbers ("Apgar 8 and 9")."""
    merged, ends = _joined(ranges)
    at = bisect_right(ends, start)                 # the first that ends behind the start
    near: list[tuple[int, int]] = []
    while at < len(merged) and merged[at][0] < end:
        near.append(merged[at])
        at += 1
    if any(s <= start and end <= e for s, e in near):
        return True
    if text is None or not near:
        return False
    rest = "".join(" " if any(s <= i < e for s, e in near) else text[i] for i in range(start, end))
    return bool(_LEFTOVER.match(rest))


# Small words inside the name of a place or an organisation: "Our Lady of Sorrows Hospital", "Port of Duluth".
_PLACE_JOINERS = {"of", "the", "and", "for", "or", "on", "upon", "at", "by", "in", "&"}


def trim_name(text: str, start: int, end: int, place: bool = False) -> tuple[int, int]:
    """Cut a capitalised name at its first lower-case word that is not a name particle. The name of a place or an
    organisation (`place`) goes on over a small word when a capitalised one follows."""
    value = mended(text[start:end])                      # "0kafor, Ngozi" starts with a letter
    if not any(c.isupper() for c in value) or value.isupper():
        return start, end
    for m in _TOKEN.finditer(value):
        word = m.group(0)
        if place and re.match(r"d['’][^\W\d_a-z]", word):
            continue                                     # "Coeur d'Alene"
        if place and word.lower() in _PLACE_JOINERS and re.match(r"[ \t](?:the[ \t])?[^\W\d_a-z]", value[m.end():m.end() + 6]):
            continue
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


# Of the words that are names too, those charts use as words: "Will follow up", "Iris coloboma", "Frank blood".
_CHART_WORDS = frozenset("""bone board center will may mark bill frank drew max gene art rose iris pat skip grant chase hope grace faith joy case ward page post call miles rich crystal
sandy don rocky general child comfort hand head home day fall level core amber august march dawn summer spring price young long short street field cook baker glass stone normal reading mobile walker brown white green black bush""".split())


def chart_word(text: str, start: int, end: int) -> bool:
    """A word charts use, written where its capital says nothing (a sentence start, a line in capitals), small, or
    joined to the next word."""
    word = text[start:end].split("-")[0].strip(" .,'’")
    return word.lower() in _CHART_WORDS and (not (word.istitle() or word.isupper()) or sentence_start(text, start) or caps_line(text, start)
                                             or re.search(r"(?i)\b(?:a|an|the|his|her|their|with|w/)[ \t]+$", text[max(0, start - 8):start]) is not None
                                             and re.match(r"[ ][a-z]", text[end:end + 2]) is not None) \
        or compound_word(text[start:end]) or re.match(r"-[a-z]", text[end:end + 2]) is not None


def _asked(s, kind: str) -> dict:
    return {"kind": kind, "entity": s.entity, "start": s.start, "end": s.end, "score": round(s.score, 3), "sources": sorted(s.sources)}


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
        if s.entity == "ORGANIZATION" and _project_or_award(text, s.start, s.end):
            moved.append({"kind": "near_miss", "entity": "ID", "start": s.start, "end": s.end,
                          "score": round(s.score, 3), "sources": sorted(s.sources)})
            continue
        if s.entity == "ORGANIZATION" and "\n" in value and _ROLE.search(text[max(0, s.start - 40):s.start]):
            # PDF text blocks can join the end of a job title to the employer on the next line.
            team, _, employer = value.partition("\n")
            if team.strip() and employer.strip() and "\n" not in employer:
                moved.append({"kind": "near_miss", "entity": "ID", "start": s.start,
                              "end": s.start + len(team.rstrip()), "score": round(s.score, 3), "sources": sorted(s.sources)})
                kept.append(_replace(s, start=s.end - len(employer.lstrip())))
                continue
        if s.entity in ("ORGANIZATION", "HOSPITAL", "LOCATION", "CITY", *NAME_TYPES) and compound_word(value):
            continue                                     # "Faith-based", "Penny-sized", "Amber-colored": one word
        if s.entity in ("ORGANIZATION", "HOSPITAL", "LOCATION", "CITY") and len(_tokens(value)) == 1 \
                and _tokens(value)[0].lower() in GIVEN_WORD_NAMES and word_use(text, s.start, s.end):
            if not chart_word(text, s.start, s.end):
                moved.append(_asked(s, "near_miss"))     # "Mercy records", "our Chase entrance"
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
                    or field_label_before(before) or s.evidence.get("rules", 0) >= 0.85      # "Cardiology (Miller)", "Ward RN"
                if not evidence and person_context(text, s.start, s.end):
                    if _shape(words[0]) in ("lower", "odd") and not caps_line(text, s.start):
                        moved.append({"kind": "common_word_name", "entity": s.entity, "start": s.start, "end": s.end,
                                      "score": round(s.score, 3), "sources": sorted(s.sources)})
                    else:
                        kept.append(s)                   # "Will reports", "spoke with Will", "Will's mother"
                    continue
                if not evidence and word_use(text, s.start, s.end):
                    if not chart_word(text, s.start, s.end):
                        moved.append(_asked(s, "common_word_name"))       # "Pearl need a repeat CT", "Constance berries"
                    continue                             # "Will follow up", "Drew blood", "MAX ASSIST"
                if not (evidence or words[0].lower() in known):
                    if _shape(words[0]) in ("lower", "odd"):
                        continue                         # "will", "wIll": a word, left as written
                    moved.append({"kind": "common_word_name", "entity": s.entity, "start": s.start, "end": s.end,
                                  "score": round(s.score, 3), "sources": sorted(s.sources)})
                    continue
        elif s.entity in ("CITY", "ORGANIZATION", "HOSPITAL", "LOCATION") and any(c.isupper() for c in value):
            start, end = trim_name(text, s.start, s.end, place=True)  # "Black tarry" -> "Black"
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
    "underwriters",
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
    return word_use(text, start, end) and chart_word(text, start, end)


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
    if value.split()[0].rstrip(".").lower() in _TITLE_TOKENS or titled(text, start) or _BEFORE_EVIDENCE.search(before) or _AFTER_EVIDENCE.match(after) or field_label_before(before):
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
    _PROJECT_TITLE,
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



# -- generic nouns (2026-12-12) ---------------------------------------------------------------------------
# Words that name a role, a relation, a kind of place or a kind of detail, never a person, a place or an
# employer: a model's weak guess made only of them is not asked about ("employers", "full name").
_GENERIC = {
    "employer", "employers", "clinician", "clinicians", "doctor", "doctors", "physician", "physicians",
    "nurses", "provider", "providers", "patient", "patients", "person", "people", "child", "children",
    "son", "sons", "daughter", "daughters", "parent", "parents", "mother", "father", "brother", "brothers",
    "sister", "sisters", "wife", "husband", "spouse", "partner", "relative", "relatives", "roommate",
    "roommates", "guardian", "caregiver", "neighbor", "neighbour", "in", "law", "laws", "inlaw", "inlaws",
    "name", "names", "full", "first", "last", "middle", "given", "surname", "owner", "patient's", "patients'",
    "city", "cities", "town", "towns", "country", "countries", "state", "states", "county", "counties",
    "region", "province", "precinct", "postcode", "zip", "code", "codes", "address", "street", "number",
    "numbers", "unit", "place", "places", "same", "character", "characters", "identical", "triplet",
    "triplets", "twin", "twins", "his", "her", "their", "my", "our", "your", "its",
}
# Words that are never a name, even with a capital at the start of a sentence ("Same person, same code").
_NEVER_NAMES = {"same", "the", "a", "an", "get", "gets", "this", "that", "these", "those"}


def titled(text: str, start: int) -> bool:
    """A courtesy title right before it, in any casing: "mr good", "mrs hand"."""
    return re.search(r"(?i)\b(?:mr|mrs|ms|miss)\.?[ ]$", text[max(0, start - 6):start]) is not None


def generic_words(value: str) -> bool:
    """A weak guess made only of generic nouns, not an identifier (fewer items to check, 2026-12-12).
    Names that are also words (hope, bill, will) are left to the word-name rules (D-49)."""
    words = [w.lower() for w in re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", value)]
    if not words or any(w in GIVEN_WORD_NAMES or w in WORD_NAMES for w in words):
        return False
    if all(w in _NEVER_NAMES for w in words):
        return True
    return value == value.lower() and all(w in _GENERIC or w in _EVERYDAY or w in _NEVER_NAMES for w in words)
