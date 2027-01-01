"""Detection engines exposed as Presidio recognizers.

Engines
-------
rules    Clinical regex recognizers defined here (labelled IDs, dates, ages, addresses,
         titled names) plus Presidio's predefined pattern recognizers.
spacy    Presidio's SpacyRecognizer (en_core_web_lg NER: PERSON, GPE, ORG, FAC, DATE).
gliner2  Fastino GLiNER2-PII (fastino/gliner2-privacy-filter-PII-multi, Apache-2.0, CPU).
nvidia   NVIDIA GLiNER-PII (nvidia/gliner-PII, NVIDIA Open Model License).
openmed  OpenMed clinical PII model (OpenMed-PII-SuperClinical-Small-44M-v1, Apache-2.0, CPU).

Every engine runs locally. The remote Azure Health Data Services engine of the cloud prototype
was removed: no document content may leave the machine (CLAUDE.md invariant 1, SEC-1).

All recognizers emit canonical entity names from deid.taxonomy.
"""

from __future__ import annotations

import bisect
import logging
import os
import re
from functools import lru_cache
from typing import Callable, Iterable, Iterator

from presidio_analyzer import AnalysisExplanation, EntityRecognizer, RecognizerResult

from .chart_patterns import _no_name, chart_hits, name_run
from .deadline import check
from .misread import mended_lines
from .models import model_path, verify_model_dir
from .names import COMMON_WORDS, PARTICLES
from .rule_runner import Rules
from .taxonomy import CANONICAL, GLINER_LABELS, OPENMED_MAP, to_canonical

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Text chunking (GLiNER-family models have a bounded context window). Chunks break on newlines or sentence ends so entities are
# not split.
# ---------------------------------------------------------------------------

_SENT_END = re.compile(r"(?<=[.!?;])\s+|\n+")


def chunk_text(text: str, max_chars: int = 1000) -> Iterator[tuple[int, str]]:
    """Yield (offset, chunk) pairs covering `text` with chunks of at most ~max_chars."""
    if len(text) <= max_chars:
        yield 0, text
        return
    start = 0
    n = len(text)
    while start < n:
        check()
        end = min(start + max_chars, n)
        if end < n:
            window = text[start:end]
            cut = None
            for m in _SENT_END.finditer(window):
                if m.start() > max_chars * 0.4:
                    cut = m.end()
            if cut is None:
                ws = window.rfind(" ")
                cut = ws + 1 if ws > max_chars * 0.4 else len(window)
            end = start + cut
        yield start, text[start:end]
        start = end


# ---------------------------------------------------------------------------
# Clinical regex recognizer
# ---------------------------------------------------------------------------

_MONTH = (r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|"
          r"Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)")
# Month names in French, Spanish, German, Italian and Portuguese (QA-001): "14. März 2025", "14 de marzo de 2025".
_MONTH_INTL = (r"(?:janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|d[ée]cembre|"
               r"enero|febrero|marzo|abril|mayo|junio|julio|agosto|sep?tiembre|octubre|noviembre|diciembre|"
               r"januar|j[äa]nner|februar|m[äa]rz|maerz|juni|juli|oktober|dezember|"
               r"gennaio|febbraio|aprile|maggio|giugno|luglio|settembre|ottobre|dicembre|"
               r"janeiro|fevereiro|mar[çc]o|junho|julho|setembro|outubro|novembro|dezembro)")
_DIGIT_WORD = r"(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)"
_ID = r"(?=[A-Za-z0-9-]*\d)[A-Za-z0-9][A-Za-z0-9-]{3,19}"  # must contain a digit
_MARK = r"(?:number\b|num\b\.?|no\b\.?|id\b|#)"
_SHORT_ID = r"(?=[A-Za-z0-9-]{0,2}\d)[A-Za-z0-9](?:[A-Za-z0-9-]?[A-Za-z0-9])?(?![\w-]|[./:]\d|[ ]+of[ ]+\d)"  # one to three characters
_LBL_SEP = r"(?i:\s*(?:id|no\.?|number|num|#)?\s*[:#]?\s*)"
# A name token: capitalized word with at least one lowercase letter (excludes MRN, DOB).
# Latin-1 and Latin Extended-A letters are included so "José Peña-Álvarez" and "Łukasz" match.
# Latin Extended Additional holds the Vietnamese letters, capitals and small ones in turn.
_UP = "A-ZÀ-ÖØ-ÞĀ-ɏΑ-ΩΆ-ΏА-ЯЁḀ-ỿ"         # Latin, Greek and Cyrillic capitals
_LO = "a-zß-öø-ÿĀ-ɏα-ωά-ώа-яёḀ-ỿ"
_NAME_TOK = rf"(?:[{_UP}][{_LO}][{_UP}{_LO}'’-]*|[{_UP}]['’][{_UP}][{_LO}][{_UP}{_LO}'’-]*)"     # "O'Neil-Watkins" whole
# A name may start only where a run of name characters starts ("Aa'-Aa'-..." is tried once, not from each
# capital in it): without this, two credential patterns took quadratic time on such a run (SEC-10).
_RUN_START = rf"(?<![{_UP}{_LO}'’-])"
_STATE_ABBR = (r"(?:AL|AK|AZ|AR|CA|CO|CT|DE|DC|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|"
               r"MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|"
               r"AS|GU|MP|PR|VI|FM|MH|PW|AA|AE|AP)")      # territories, freely associated states, military
# Words that commonly follow a kinship word and are not names.
_KIN_STOP = (r"(?:who|whom|whose|which|that|is|was|has|had|have|will|would|can|could|says|said|reports|"
             r"reported|states|stated|called|calls|lives|lived|and|or|but|with|at|in|on|of|for|to|from|"
             r"by|about|as|are|were|does|did|also|then|today|yesterday|tomorrow|here|there|present|"
             r"accompanied|accompanies|drives|drove|helps|helped|manages|managed|brought|brings|"
             r"passed|died|works|worked|recently|currently|now|again|alone|too|both|all|the|a|an|his|"
             r"her|their|our|my|your|its|this|these|those|being|been|be|not|no|later|earlier|first|"
             r"last|next|older|younger|oldest|youngest|age|aged|years|year|months|month|"
             r"denies|denied|deceased|died|dead|alive|living|healthy|well|unknown|adopted|"
             r"history|hx|diagnosed|dx|negative|positive|status|"
             r"rheumatoid|arthritis|lupus|gout|psoriasis|psoriatic|osteoporosis|osteoarthritis|"
             r"hypertension|htn|diabetes|dm|cancer|ca|stroke|cva|mi|cad|chf|copd|asthma|dementia|"
             r"alzheimer|parkinson|thyroid|hypothyroidism|hyperthyroidism|depression|anxiety|"
             r"kidney|renal|liver|heart|lung|breast|colon|prostate|leukemia|lymphoma|"
             r"smoker|smokes|smoked|drinks|etoh|nonsmoker|cardiac|vascular|autoimmune|"
             r"pmh|fhx|fh|ra|sle|oa|ibd|ckd|esrd|afib|dvt|pe)")
# Words that cannot start a lower-case name after "patient"/"pt" or a name label.
_LOWER_NAME_STOP = (r"is|was|has|had|have|be|been|being|feels|felt|seems|appears|remains|continues|reports|states|"
                    r"denies|says|presents|returns|came|comes|arrived|here|now|today|also|still|then|the|a|an|his|her|"
                    r"their|not|no|doing|did|does|tolerating|tolerated|ambulating|walking|sitting|lying|resting|"
                    r"sleeping|eating|alert|awake|oriented|stable|comfortable|afebrile|seen|will|would|can|could|"
                    r"should|may|might|must|need|needs|return|call|come|go|follow|start|stop|take|continue|see|get|"
                    r"try|receive|undergo|to|for|with|at|in|on|of|and|or|but|none|n/a|na|unknown|same|see|refer|"
                    r"reports|education|instructed|advised|counseled|given|received|discharged|admitted|transferred|"
                    r"wife|husband|spouse|partner|mother|father|mom|dad|son|daughter|sister|brother|family|friend|aunt|uncle|niece|nephew|"
                    r"grandson|granddaughter|grandmother|grandfather|caregiver|guardian")
_KIN_WORDS = (r"(?:wife|husband|spouse|daughter|son|mother|father|sister|brother|niece|nephew|aunt|uncle|"
              r"partner|fianc[eé]e?|caregiver|grandson|granddaughter|grandmother|grandfather|guardian|"
              r"stepson|stepdaughter|stepmother|stepfather|son-in-law|daughter-in-law|friend|neighbou?r)")
_FAMILY_HISTORY_LINE = re.compile(r"(?i)\b(?:family history|family hx|fhx|fh\s*:)")
_STREET_SUFFIX = (r"(?:Street|St|Avenue|Ave|Road|Rd|Boulevard|Blvd|Drive|Dr|Lane|Ln|Court|Ct|"
                  r"Way|Place|Pl|Terrace|Ter|Parkway|Pkwy|Circle|Cir|Highway|Hwy|Trail|Trl|Square|Sq|"
                  r"Garden|Gardens|Lodge|Village|Villages|Ridge|Ridges|Crossing|Crossroad|Point|Points|"
                  r"Mission|Hill|Hills|Park|Glen|Glens|Shoal|Shoals|Heights|Hts|Loop|Run|Row|Pass|"
                  r"Path|Pike|Plaza|Port|Prairie|Ranch|Mill|Mills|Manor|Meadow|Meadows|Estate|Estates|"
                  r"Fork|Forks|Grove|Groves|Harbor|Haven|Isle|Junction|Key|Knoll|Lake|Lakes|Landing|"
                  r"Light|Lights|Neck|Orchard|Oval|Overpass|Spring|Springs|Station|Stravenue|Summit|"
                  r"Throughway|Trace|Track|Tunnel|Turnpike|Union|Unions|Valley|Valleys|Via|View|Views|"
                  r"Vista|Walk|Walks|Wall|Well|Wells|Bypass|Burg|Brook|Brooks|Bridge|Branch|Bluff|"
                  r"Bluffs|Bend|Beach|Camp|Canyon|Cape|Causeway|Center|Centers|Cliff|Cliffs|Club|"
                  r"Common|Commons|Corner|Corners|Course|Courts|Cove|Coves|Creek|Crescent|Crest|Curve|"
                  r"Dale|Dam|Divide|Drives|Expressway|Extension|Falls|Ferry|Field|Fields|Flat|Flats|"
                  r"Ford|Fords|Forest|Forge|Forges|Fort|Freeway|Gateway|Green|Greens|Harbors|Inlet|"
                  r"Island|Islands|Locks|Lock|Mall|Motorway|Mount|Mountain|Mountains|Radial|Ramp|"
                  r"Rapid|Rapids|Rest|Route|Shore|Shores|Skyway|Spur|Spurs|Stream|Streets|Ville|"
                  # Remaining USPS suffixes, plural forms first so "Burgs" is not cut to "Burg"
                  r"Alley|Burgs|Circles|Extensions|Fall|Hollow|Junctions|Keys|Knolls|Land|Loaf|"
                  r"Manors|Mews|Parks|Parkways|Passage|Pines|Pine|Plains|Plain|Ports|River|Roads|"
                  r"Rue|Squares|Trafficway|Underpass|Viaduct|Ways)")

_WEEKDAY = r"(?:Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)(?:day|nesday|sday|rsday|urday)?\.?"
_ORDINAL_WORD = (r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|"
                 r"thirteenth|fourteenth|fifteenth|sixteenth|seventeenth|eighteenth|nineteenth|twentieth|"
                 r"twenty[- ](?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth)|thirtieth|"
                 r"thirty[- ]first)")
# Dates written in full; a weekday before one is part of the date (held-out benchmark, D-36).
_DATE_FORMS = (r"(?:" + _MONTH + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}"
               r"|\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH + r"\.?,?\s+\d{4}"
               r"|\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})"
               r"|(?:19|20)\d{2}[-/]\d{1,2}[-/]\d{1,2}"
               r"|\d{1,2}-" + _MONTH + r"-(?:\d{4}|\d{2})"
               r"|" + _MONTH + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?)")
# Specialties and services written before a consultant's surname in brackets: "Cardiology (Weaver)".
_SERVICE = (r"(?:cardiology|nephrology|neurology|neurosurgery|oncology|hematology|pulmonology|pulmonary|"
            r"gastroenterology|gi|endocrinology|endocrine|rheumatology|dermatology|urology|gynecology|obstetrics|"
            r"ob/gyn|ophthalmology|ent|otolaryngology|orthopedics|ortho|psychiatry|psychology|surgery|"
            r"general surgery|vascular surgery|anesthesia|anesthesiology|radiology|pathology|pediatrics|"
            r"geriatrics|palliative care|infectious disease|id|critical care|icu|hospitalist|hospital medicine|"
            r"internal medicine|family medicine|emergency medicine|ed|er|pharmacy|physical therapy|pt|ot|"
            r"social work|nutrition|team|service|consult|consultant|attending|resident|fellow|surgeon)")
# Eponyms that can sit in brackets after a specialty without naming a person ("Neurology (Parkinson)").
_EPONYM_WORDS = (r"(?:Parkinson|Alzheimer|Crohn|Hashimoto|Raynaud|Sjogren|Behcet|Still|Felty|Heberden|"
                 r"Bouchard|Wilson|Bell|Huntington|Graves|Addison|Cushing|Hodgkin|Kawasaki|Lyme|Paget|"
                 r"Marfan|Reiter|Tourette|Guillain|Barre|Meniere|Wegener|Takayasu|Kaposi|Lou Gehrig)")

_STREET = (r"\b\d{1,6}[ \t]+(?:[NSEW]\.?[ \t]+)?(?:[A-Z][a-zA-Z]+[ \t]+){1,3}" + _STREET_SUFFIX
           + r"\b\.?(?:,?[ \t]+(?:Apt|Suite|Ste|Unit|#)\.?[ \t]*[A-Za-z0-9-]+)?")

# (canonical entity or None for classifier, regex, score). A named group "v" marks the
# value span when the regex also matches a label such as "MRN:".
_PATTERNS: list[tuple[str | None, str, float]] = [
    # Labelled identifiers
    ("SSN", r"\b(?i:ssn|social security(?: number| no\.?)?)\s*[:#]?\s*(?P<v>\d{3}-?\d{2}-?\d{4})\b", 0.95),
    ("SSN", r"\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b", 0.85),
    ("MRN", r"\b(?i:mrn|mr#|medical record(?: number| no\.?| #)?|chart(?: number| no\.?| #))\s*[:#]?\s*(?P<v>" + _ID + r")\b", 0.95),
    # After a label that names nothing else, one figure is a record number ("MRN: 7", "Chart #77"); "Chart 2" may be a
    # figure and "Chart #2 of 3" a part, and "Chart: 2 views" counts, so a bare colon needs the end of the field.
    ("MRN", r"\b(?i:m\.?r\.?n\b\.?(?:[ ]?" + _MARK + r")?|mr[ ]?#|(?:medical record|chart)[ ]?" + _MARK + r")[ \t]*(?i:is\b)?[ \t]*[:#=]{0,2}[ \t]*(?P<v>" + _SHORT_ID + r")", 0.95),
    ("MRN", r"\b(?i:medical record|chart)[ \t]*:[ \t]*(?P<v>" + _SHORT_ID + r")(?=[ \t]*(?:$|[\n,;.)|]|[ ]{2}|\t))", 0.95),
    ("ID", r"\b(?i:(?:patient|pt)[ ]?id\b[ ]?" + _MARK + r"?)[ \t]*[:#=]{0,2}[ \t]*(?P<v>" + _SHORT_ID + r")", 0.9),
    ("MRN", r"\b(?i:(?:old|prior|previous|former|new) chart|chart id)\s*[:#]\s*(?P<v>" + _ID + r")\b", 0.95),
    ("HEALTH_PLAN", r"\b(?i:member|subscriber|policy|insurance|beneficiary|medicaid|medicare|plan|group)" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.9),
    ("ACCOUNT", r"\b(?i:account|acct|billing|invoice)" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.9),
    ("LICENSE", r"\b(?i:license|lic\.?|dea|npi|certificate)" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.9),
    ("DEVICE", r"\b(?i:serial|device|implant|pacemaker|s/n|sn)" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.9),
    ("VEHICLE", r"\b(?i:license plate|plate|vin)" + _LBL_SEP + r"(?P<v>[A-Z0-9-]{5,17})\b", 0.9),
    ("ID", r"\b(?i:patient id|pt id|encounter|visit id|claim|case|accession|specimen)" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.85),
    ("ID", r"\b(?i:rx|prescription)" + _LBL_SEP + r"(?P<v>[A-Z]?\d{5,12})\b", 0.9),
    # Contact
    # Starts only where a run of address characters starts: a long run without "@" (a base64 picture in a
    # Markdown file) is then tried once, not from each of its characters (SEC-10).
    ("EMAIL", r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", 0.99),
    ("URL", r"\b(?:https?://|www\.)[^\s<>\"']+[^\s<>\"'.,;:)]", 0.95),
    ("IP", r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b", 0.9),
    (None, r"(?<![\d-])(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]?\d{3}[\s.-]\d{4}\b(?:\s*(?:x|ext\.?)\s*\d{1,5})?", 0.9),  # PHONE / FAX
    # A phone number read out digit by digit: "four one nine, five five five, zero one eight two" (QA-008).
    ("PHONE", r"\b(?i:" + _DIGIT_WORD + r")(?:[ \t]*[,.-]?[ \t]+(?i:" + _DIGIT_WORD + r")){6,}\b", 0.85),
    # Social media handles (QA-018): after a service name, or with a digit, underscore or dot inside.
    ("USERNAME", r"\b(?i:instagram|twitter|tiktok|facebook|snapchat|telegram|whatsapp|linkedin|threads|skype|discord|"
                 r"reddit|social media|handle|user ?name|user id|login)\b[^\n@:]{0,20}(?::[ \t]*@?|[ \t]@)"
                 r"(?P<v>[A-Za-z0-9_][A-Za-z0-9_.-]{1,29}[A-Za-z0-9_])(?![\w@])", 0.85),
    ("USERNAME", r"(?<![\w.@/])@(?P<v>(?=[A-Za-z0-9_.]*[\d_]|[A-Za-z0-9_]+\.[A-Za-z0-9_])[A-Za-z][A-Za-z0-9_.]{1,28}[A-Za-z0-9_])(?![\w@])", 0.8),
    # Hardware (MAC) address of a device.
    ("DEVICE", r"(?<![0-9A-Fa-f:-])(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])", 0.9),
    # Biometric template or sample identifiers (Safe Harbor P).
    ("BIOMETRIC", r"\b(?i:fingerprint|voice ?print|retinal?(?: scan)?|iris scan|face ?id|facial recognition|palm ?print|"
                  r"biometric)(?:[ \t]+(?i:template|scan|record|sample|hash|profile))?" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.9),
    # A licence number written with a letter prefix and a full stop: "RN.0912345".
    ("LICENSE", r"\b(?i:license|licence|lic\.?)" + _LBL_SEP + r"(?P<v>[A-Z]{1,3}\.\d{5,9})\b", 0.92),
    ("ID", r"\b(?i:DNI|national id(?:entification)?)(?: number)?" + _LBL_SEP + r"(?P<v>" + _ID + r")\b", 0.92),
    # National insurance and identity numbers of other countries are Social Security numbers in kind.
    ("SSN", r"\b(?:NIR|INSEE|NINO|(?i:national insurance(?: number| no\.?)?|num[ée]ro de s[ée]curit[ée] sociale))"
            + _LBL_SEP + r"(?P<v>\d(?:[ \t]?\d){10,16}|[A-Z]{2}[ \t]?\d{2}[ \t]?\d{2}[ \t]?\d{2}[ \t]?[A-Z])(?!\d)", 0.9),
    # Dates (years alone are permitted by Safe Harbor and are not matched)
    ("DATE", r"\b\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})\b", 0.9),
    ("DATE", r"\b(?:19|20)\d{2}-\d{1,2}-\d{1,2}\b", 0.9),
    ("DATE", r"\b" + _MONTH + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b", 0.9),
    ("DATE", r"\b\d{1,2}(?:st|nd|rd|th)?\s+" + _MONTH + r"\.?,?\s+\d{4}\b", 0.9),
    ("DATE", r"\b" + _MONTH + r"\.?\s+\d{1,2}(?:st|nd|rd|th)?\b(?!,?\s+\d{4})", 0.75),
    ("DATE", r"\b" + _MONTH + r"\.?,?\s+(?:19|20)\d{2}\b", 0.8),
    ("DATE", r"\b\d{1,2}/\d{1,2}\b(?!/)", 0.55),
    ("DATE", r"\b(?:19|20)\d{2}/\d{1,2}/\d{1,2}\b", 0.9),
    ("DATE", r"\b\d{1,2}-" + _MONTH + r"-(?:\d{4}|\d{2})\b", 0.9),
    ("DATE", r"\b" + _WEEKDAY + r",?\s+" + _DATE_FORMS + r"\b", 0.92),
    ("DATE", r"\b(?i:the)\s+(?:\d{1,2}(?:st|nd|rd|th)|(?i:" + _ORDINAL_WORD + r"))\s+(?i:of)\s+" + _MONTH
             + r"\b(?:,?\s+\d{4}\b)?", 0.9),
    # A date of birth glued to its label or written as eight digits ("DOB01021950", "dob01/02/1950").
    ("DATE", r"(?<![A-Za-z])(?i:dob|d\.o\.b\.?|date of birth|birth ?date)[ \t]*[:#]?[ \t]*"
             r"(?P<v>\d{8}|\d{1,2}[./-]\d{1,2}[./-](?:\d{4}|\d{2}))(?!\d)", 0.95),
    ("DATE", r"\b\d{1,2}\.\d{1,2}\.(?:19|20)\d{2}\b", 0.85),                   # "03.14.2026"
    # Dates written in French, Spanish, German, Italian or Portuguese (QA-001).
    ("DATE", r"\b\d{1,2}(?:\.|er|º|°)?[ \t]+(?:(?i:de|del|di)[ \t]+)?(?i:" + _MONTH_INTL + r")\.?(?:[ \t]+(?i:de|del))?,?[ \t]+"
             r"(?:18|19|20)\d{2}\b", 0.9),
    ("DATE", r"\b\d{1,2}(?:\.|er|º|°)?[ \t]+(?:(?i:de|del|di)[ \t]+)?(?i:" + _MONTH_INTL + r")\b(?!\.?(?:[ \t]+(?i:de|del))?,?[ \t]+\d{4})", 0.6),
    ("DATE", r"\b(?i:" + _MONTH_INTL + r")[ \t]+(?:(?i:de|del)[ \t]+)?(?:18|19|20)\d{2}\b", 0.8),
    # A year of birth after its label. A year is permitted by Safe Harbor unless it shows an age over
    # 89; the filter and the transform decide (QA-002).
    ("DATE", r"(?<![A-Za-z])(?i:dob|d\.o\.b\.?|date of birth|birth ?date|year of birth|birth year|born(?: in)?)"
             r"[ \t]*[:#]?[ \t]*(?P<v>(?:18|19|20)\d{2})\b(?![/.-]\d)", 0.9),
    # Ages (the transform decides: only ages over 89 are identifiers; more ways to write one in deid/chart_patterns.py)
    ("AGE", r"\b(?P<v>\d{1,3})[- ](?:year|yr)s?[- ]old\b", 0.9),
    ("AGE", r"\b(?i:age[d]?|aged)\s*:?\s*(?P<v>\d{1,3})\b", 0.85),
    ("AGE", r"\b(?P<v>\d{1,3})\s*(?i:yo|y/o|y\.o\.|yrs? old)\b", 0.85),
    # Geography
    # One line only: "2025<blank line>Dear Dr." is not an address (found in the download re-scan).
    ("STREET", _STREET, 0.9),
    # The city right after a street address, when no state follows ("..., Suite 683, South Morganport
    # in 1 week"; held-out benchmark, D-36). The comma is required, so a new sentence is not a city.
    ("CITY", _STREET + r",[ \t]+(?P<v>[" + _UP + "][" + _LO + "]+(?:[ \t][" + _UP + "][" + _LO + r"]+){0,2})\b(?![ \t]*,?[ \t]*" + _STATE_ABBR + r"\b)", 0.8),
    ("STREET", r"\b(?i:p\.?\s?o\.?\s+box)\s+\d+\b", 0.9),
    # Places smaller than a state: a county, a precinct, a census tract (QA-003, QA-006).
    ("LOCATION", r"\b(?:[A-Z][a-z]+[ \t]){1,3}(?:County|Parish|Borough|Township|Twp)\b", 0.85),
    ("LOCATION", r"\b(?i:precinct|census tract|block group|voting district|school district|electoral ward)[ \t]+"
                 r"(?:(?i:no\.?|number)[ \t]*|#[ \t]*)?\d{1,5}[A-Za-z]?\b", 0.85),
    # GPS coordinates: latitude and longitude with at least four decimals, or after a label.
    ("LOCATION", r"(?<![\d.])[-+]?\d{1,2}\.\d{4,8}°?[ \t]*[NS]?,[ \t]*[-+]?\d{1,3}\.\d{4,8}°?[ \t]*[EW]?(?![\d.])", 0.9),
    ("LOCATION", r"\b(?i:gps|coordinates?|lat(?:itude)?(?:[ \t]*/[ \t]*long?(?:itude)?)?)\b[^\n\d+-]{0,25}"
                 r"(?P<v>[-+]?\d{1,2}\.\d{2,8}°?[ \t]*[NS]?,[ \t]*[-+]?\d{1,3}\.\d{2,8}°?[ \t]*[EW]?)(?![\d.])", 0.9),
    ("ZIP", r"\b" + _STATE_ABBR + r",? (?P<v>\d{5}(?:-\d{4})?)\b", 0.9),
    ("ZIP", r"\b(?i:zip(?: code)?|postal code)\s*:?\s*(?P<v>\d{5}(?:-\d{4})?)\b", 0.95),
    # A hyphen is a regex word boundary inside a name. Never re-scan the remaining
    # suffix of an entire hyphenated word at every such boundary.
    ("HOSPITAL", r"\b(?<![A-Za-z'&-]['&-])(?:St\.? )?(?:(?!(?:MD|DO|NP|RN|PA|PhD|FACR)\b)[A-Z][a-zA-Z'&-]+ ){1,4}(?:Hospital|Medical Center|Medical Group|Clinic|Health System|Healthcare|Health|Infirmary|Rheumatology|Associates|Specialists|Physicians)\b", 0.7),
    # Names introduced by titles or field labels
    (None, r"\b(?P<t>Dr|Mr|Mrs|Ms|Miss|Mx)\.? (?P<v>" + _NAME_TOK + r"(?: [A-Z]\.)?(?: " + _NAME_TOK + r"){0,2})", 0.85),
    ("PATIENT", r"\b(?<!(?i:employer|facility|hospital|pharmacy) )(?<!(?i:company|product|program) )(?<!(?i:school|clinic|agency) )(?<!(?i:brand) )(?<!(?i:drug|test|file|plan) )"
                r"(?i:patient(?: name)?|pt(?: name)?|name|caller|guardian|proxy)[ \t]*:[ \t]*(?P<v>" + _NAME_TOK + r"(?:,? (?:" + _NAME_TOK + r"|[A-Z]\.)){1,3})", 0.9),
    # A name in capitals after the label, on a header line: "PATIENT: MARIA GONZALEZ    MRN 4482913".
    ("PATIENT", r"\b(?i:patient(?: name)?|pt(?: name)?)[ \t]*:[ \t]*(?P<v>(?!(?:" + r"|".join((
        "EDUCATION", "INSTRUCTIONS?", "HISTORY", "INFORMATION", "NAME", "COPY", "STATUS", "PORTAL", "VISIT", "CARE",
        "PLAN", "SUMMARY", "NOTES?", "CONSENT", "IDENTIFICATION", "DEMOGRAPHICS", "PROVIDED", "GIVEN", "NEW",
        "ESTABLISHED", "DECLINED", "REFUSED", "UNKNOWN", "SEE", "NONE", "N/A", "SELF", "STABLE", "ALERT", "SEEN",
        "REPORTS?", "DENIES", "STATES", "PRESENTS", "COMPLAINS?", "IS", "WAS", "HAS", "WILL", "AND", "OR", "THE", "NOT",
        "ID", "MRN", "DOB", "AGE", "SEX")) + r")\b)[A-Z][A-Z'-]+(?:,?[ \t](?!(?:MRN|DOB|AGE|SEX|ID)\b)[A-Z][A-Z'-]+){1,3})"
                r"(?=[ \t]{2,}|[ \t]*(?:\n|$|\(|#|,[ \t]*(?i:mrn|dob|age)))", 0.85),
    # The same label in Spanish, French, German, Italian and Portuguese.
    ("PATIENT", r"\b(?i:paciente|patiente?|patientin|paziente|nombre|nom|nome)[ \t]*:[ \t]*(?P<v>" + _NAME_TOK
                + r"(?:,? (?:(?:de la|de los|de las|del|de|la|van der|van|von|di|da|dos|das|do) )?(?:" + _NAME_TOK + r"|[A-Z]\.)){1,4})", 0.9),
    ("DOCTOR", r"\b(?i:attending|provider|physician|pcp|referring(?: physician| provider)?|signed by|electronically signed by|cc)[ \t]*:[ \t]*(?P<v>" + _NAME_TOK + r"(?:,? (?:" + _NAME_TOK + r"|[A-Z]\.)){1,3})", 0.9),
    ("DOCTOR", r"(?<!\b[Ii]n )(?<![Ff]rom )(?<![Nn]ear )" + _RUN_START + r"(?P<v>" + _NAME_TOK + r"(?: [A-Z]\.)? " + _NAME_TOK + r"),? (?:MD|DO|NP|PA-C|RN|PhD|FACR)\b", 0.85),
    # "Referred by Ottoline Varga", "seen by Grace Bell", "accompanied by Mark Price": a full name after a
    # clinician's or a companion's verb and "by", without a colon (found 2026-12-09 on a pasted label).
    ("DOCTOR", r"\b(?i:referred|seen|examined|evaluated|reviewed|dictated|transcribed|signed|cosigned|treated|"
               r"followed|operated[ \t]+on|managed|assessed)[ \t]+(?i:by)[ \t]+(?P<v>" + _NAME_TOK + r"(?: [A-Z]\.)? "
               + _NAME_TOK + r")\b", 0.85),
    ("PERSON", r"\b(?i:accompanied|brought(?:[ \t]+in)?|driven(?:[ \t]+in)?|visited|picked[ \t]+up)[ \t]+(?i:by)[ \t]+"
               r"(?P<v>" + _NAME_TOK + r"(?: [A-Z]\.)? " + _NAME_TOK + r")\b", 0.85),
    # "Gallagher, Richard MD": surname first, then the credential (held-out benchmark, D-36).
    ("DOCTOR", r"(?<![\w.])(?P<v>(?:[A-Z]\.[ ]?){1,2}" + _NAME_TOK + r"),? (?:MD|DO|NP|PA-C|RN|PhD|FACR)\b", 0.85),      # "W. May MD"
    ("DOCTOR", _RUN_START + r"(?P<v>" + _NAME_TOK + r", " + _NAME_TOK + r"(?: [A-Z]\.?)?),? (?:MD|DO|NP|PA-C|RN|PhD|FACR)\b", 0.85),
    # "Cardiology (Weaver)": a consultant's surname in brackets after a specialty or service.
    ("DOCTOR", r"\b(?i:" + _SERVICE + r")\s*\((?:Dr\.?\s+)?(?P<v>(?!" + _EPONYM_WORDS + r"\))" + _NAME_TOK
               + r"(?: " + _NAME_TOK + r")?)\)", 0.85),
    # Another name the patient goes by: prefers to be called "Majo" (QA-005). The engine links it to the patient.
    ("PERSON", r"\b(?i:prefers? to be called|likes? to be called|goes by|nick-?named?|nick-?name(?: used by \w+)?)"
               r"[ \t]*:?[ \t]*[\"“'‘]?(?P<v>" + _NAME_TOK + r")", 0.85),
    ("PERSON", r"\b(?i:known as|a\.?k\.?a\.?|call(?:s|ed)? (?:her|him|them))[ \t]*:?[ \t]*[\"“'‘](?P<v>" + _NAME_TOK + r")[\"”'’]", 0.85),
    # The person a visit note is about, when no label says "Patient" (QA-020).
    ("PATIENT", r"\b(?:Met|Spoke|Talked|Visit|Phone call|Telephone call|Follow-up) with (?:(?:Mr|Mrs|Ms|Miss|Mx)\.? )?(?P<v>"
                + _NAME_TOK + r"(?: [A-Z]\.)? " + _NAME_TOK + r")(?=[^.\n]{0,60}\b(?:his|her|their) (?:labs?|results?|"
                r"medications?|symptoms?|treatment|care|diagnosis|imaging|condition)\b)", 0.85),
    ("PATIENT", r"\b(?:Mr|Mrs|Ms|Miss|Mx)\.? (?P<v>" + _NAME_TOK + r"(?: [A-Z]\.)?(?: " + _NAME_TOK + r"){0,2})(?= (?:reports|"
                r"denies|complains|presents|presented|states|arrived|returns|returned|was seen|is seen|is here|"
                r"tolerated|endorses)\b)", 0.85),
    # "LEWIS, TAYLOR  #HX9114867": a patient header in capitals, surname first, at the start of a
    # line and followed by an identifier cue, so headings such as "ASSESSMENT, PLAN" do not match.
    ("PATIENT", r"(?m)^[ \t]*(?P<v>[A-Z][A-Z'-]+, [A-Z][A-Z'-]+(?: [A-Z]\.?)?)(?=[ \t]*(?:#|\(|\d|(?i:mrn|dob|d\.o\.b|"
                r"age|sex|acct|account)\b)|[ \t]*\n[ \t]*(?i:dob|mrn|date of birth|d\.o\.b|#))", 0.9),
    # "McDonald, Ronald (last, first)": surname first, marked as such.
    ("PATIENT", r"(?m)^[ \t]*(?P<v>" + _NAME_TOK + r", " + _NAME_TOK + r")(?=[ \t]*\((?i:last,? first|ln,? fn|surname))", 0.9),
    # Letters read as digits in a scanned name after "Pt"/"Patient": "Pt J0hn Sm1th" (D-43).
    ("PATIENT", r"\b(?i:pt|patient)\.?[ \t]+(?P<v>(?=[A-Za-z0-9 \t]*\d)[A-Z](?=[a-z0-9]*[a-z][a-z0-9]*[a-z])[a-z0-9]{2,}"
                r"[ \t]+[A-Z](?=[a-z0-9]*[a-z][a-z0-9]*[a-z])[a-z0-9]{2,})\b", 0.85),
    # A name broken by a hyphen at the end of a line: "Pt Rob-<line break>ert Lee" (D-43).
    ("PATIENT", r"\b(?i:pt|patient)\.?[ \t]+(?P<v>[A-Z][a-z]+-\n[a-z]+(?:[ \t]+" + _NAME_TOK + r")?)", 0.85),
    # Review-only (score below the 0.30 threshold): a lower-case name after "patient"/"pt" and before a
    # reporting verb ("patient anna lee seen today"), or after a name label ("Seen: mcdonald, ronald").
    ("PATIENT", r"\b(?i:patient|pt)[ \t]+(?P<v>(?!(?:" + _LOWER_NAME_STOP + r")\b)[a-z][a-z'-]+[ \t]+"
                r"(?!(?:" + _LOWER_NAME_STOP + r")\b)[a-z][a-z'-]+)(?=[ \t]+(?:seen|says|said|reports|reported|presents|"
                r"presented|was|is|has|had|c/o|complains|denies|states|stated|here|returns|returned|came|comes|arrived|"
                r"agrees|declined|declines)\b)", 0.2),
    ("PATIENT", r"\b(?i:patient(?: name)?|pt(?: name)?|name|seen|caller|guardian|proxy)[ \t]*:[ \t]*"
                r"(?P<v>(?!(?:" + _LOWER_NAME_STOP + r")\b)[a-z][a-z'-]+(?:,?[ \t]+(?!(?:" + _LOWER_NAME_STOP
                + r")\b)[a-z][a-z'-]+){1,2})\b", 0.2),
    # Review-only signal (score below the 0.30 threshold, so it is never auto-transformed): a
    # lower-case word right after a kinship or caregiver word, as in "her daughter alicia".
    # Every detector misses lower-case names; this routes the note to REVIEW instead.
    ("PERSON", r"\b(?i:wife|husband|daughter|son|mother|father|sister|brother|niece|nephew|aunt|uncle|"
               r"partner|fianc[eé]e?|caregiver|grandson|granddaughter|grandmother|grandfather|friend|neighbou?r) "
               r"(?P<v>(?!" + _KIN_STOP + r"\b)[a-z][a-z'-]{2,})\b", 0.2),
    # A capitalized name right after a kinship or caregiver word ("daughter Ana Ruiz",
    # "son, Jacob", "Caregiver: Mateo Silva"). Conditions and verbs are excluded ("Mother Breast
    # cancer", "Father Deceased"). Safe Harbor covers identifiers of relatives and household members.
    ("PERSON", r"\b(?i:" + _KIN_WORDS + r")(?:[ \t]*[,:]?|[ \t]+of[ \t]+(?:the[ \t]+)?(?i:patient|pt)[ \t]*[,:])[ \t]*(?P<v>(?!(?i:" + _KIN_STOP + r")\b)" + _NAME_TOK
               + r"(?: (?!(?i:" + _KIN_STOP + r")\b)" + _NAME_TOK + r")?)", 0.85),
    # The patient's employer ("works at Ely Lumber Co", "retired from Harlan County Schools"):
    # Safe Harbor covers identifiers of employers.
    ("ORGANIZATION", r"\b(?i:works|worked|working|employed|employee|retired|job)\s+(?i:at|for|by|from|with)\s+"
                     r"(?:the\s+)?(?P<v>(?!(?i:home|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b)"
                     r"[A-Z][\w&'-]*(?:\s(?:(?:of|and|&|the)\s)?[A-Z][\w&'-]*){0,4})", 0.8),
    ("CITY", r"\b(?P<v>[" + _UP + "][" + _LO + "]+(?: [" + _UP + "][" + _LO + "]+){0,2}),? (?:" + _STATE_ABBR + r"|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming)\b(?=,|\.|;|\)|\s+\d{5}|[ \t]*\n|[ \t]*$)", 0.8),
]

_FAX_CTX = re.compile(r"(?i)fax\W{0,3}(?:no\.?|number|#)?\W{0,3}$")
# A city followed by a state abbreviation with no comma and no ZIP ("Member ID", "Patient ID")
# is usually a field label. "Boise, ID" and "Boise ID 83702" stay cities.
_NOT_A_CITY = re.compile(r" " + _STATE_ABBR + r"$")
_ZIP_AFTER = re.compile(r"\s+\d{5}(?!\d)")
# Capitalized words that commonly precede a facility word without naming a facility
# ("Return To Clinic", "Follow Up Rheumatology", "Bone Health").
_FACILITY_COMMON = {
    "return", "to", "follow", "up", "followup", "bone", "health", "primary", "care", "urgent",
    "physical", "therapy", "mental", "behavioral", "family", "sports", "pain", "sleep", "heart",
    "eye", "skin", "joint", "the", "our", "your", "outpatient", "inpatient", "infusion", "home",
    "public", "community", "general", "internal", "medicine", "women's", "children's", "men's",
    "spine", "back", "foot", "hand", "lab", "laboratory", "imaging", "radiology", "and", "of",
    "new", "patient", "visit", "next", "see", "seen", "at", "in", "from", "for", "with", "per",
    "rheumatology", "cardiology", "dermatology", "neurology", "oncology", "orthopedics",
    "orthopedic", "pediatric", "pediatrics", "specialty", "specialists", "associates", "clinic",
}
_FACILITY_SUFFIX = re.compile(r"(?:Hospital|Medical Center|Medical Group|Clinic|Health System|Healthcare|"
                              r"Health|Infirmary|Rheumatology|Associates|Specialists|Physicians)$")
_DOCTOR_TRAIL = re.compile(r"(?:,|(?<![\s,]))\s+(?:MD|DO|NP|PA-C|RN|PhD|FACR)\b.*$")


# A pasted table: a first line made of column labels, then rows with the same number of cells. The
# label says what an identifier column holds, as it does for a CSV file (QA-004, QA-016).
_TABLE_COLUMNS = [
    (re.compile(r"(?i)^(?:patient[ _]?)?(?:mrn|mr#|medical record(?: (?:number|no\.?))?|chart(?: (?:number|no\.?))?)$"), "MRN"),
    (re.compile(r"(?i)^(?:ssn|social security(?: (?:number|no\.?))?)$"), "SSN"),
    (re.compile(r"(?i)^(?:member|subscriber|policy|insurance|beneficiary)[ _]?(?:id|number|no\.?|#)?$"), "HEALTH_PLAN"),
    (re.compile(r"(?i)^(?:account|acct)[ _]?(?:id|number|no\.?|#)?$"), "ACCOUNT"),
    (re.compile(r"(?i)^(?:patient[ _]?id|pt[ _]?id|encounter(?:[ _]?id)?|visit[ _]?id|claim(?:[ _]?(?:id|number))?)$"), "ID"),
]
# A trial log has its subjects by number, a list of messages by heading: one word with digits in every row.
_TABLE_SUBJECT, _SUBJECT_CODE = re.compile(r"(?i)^(?:subj(?:ect)?|participant|enrollee|case)(?:[ _]?(?:id|no\.?|number|#))?$"), re.compile(r"(?=.*\d.*\d)[A-Za-z0-9-]{3,16}")
_TABLE_CELL = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ./-]{2,24}")


# -- fields: "label: value" (contract 0.10.0) ---------------------------------------------------------
# A field starts a line, or follows a tab, a pipe, a semicolon or a wide gap; its label is read in any
# writing by contracts.tables.field_category ("Emergency contact", "pt_first_nm", "patient/firstName",
# "contact[0]/name/given[0]"). A label that names a person makes its value a name whatever the value's
# casing: "NOK: hope turner", "FIRST NAME: WILL", "patient/firstName: will".
# A record in a JSON list has a path that starts with its place ("[0]/patientName"), and a nested one a
# path longer than any written label: both are read (D-56).
_FIELD_PLACE = r"(?:(?:\[\d{1,7}\]){1,16}/)?"
_FIELD_PATH = r"(?:[^\s/:;|]{1,80}/){2,64}[^\s/:;|]{1,80}"
_FIELD_START = re.compile(r"(?:^|(?<=[\n\t|;])|(?<=\S  ))")
_GAP = re.compile(r"[ \t]*+")
_FIELD = re.compile(r"[ \t]*+(?:\(?\w{1,2}[).][ \t]+)?" + _FIELD_PLACE
                    + r"(?P<label>[^\W\d_][\w /&'’()#.\[\]-]{0,60}?|" + _FIELD_PATH + r")[ \t]*"
                    r"(?::|=|[ \t]-[ \t])[ \t]*(?=(?P<rest>[^\n\t|;]{0,200}))")      # looked at, so the next field is read too
_SMALL_SURNAME = re.compile(r"([^\W\d_a-z][\w'’-]+(?:[ ][^\W\d_a-z][\w'’.-]*){0,2})[ ](?:Do|To|So|An|My|In|On|No)")
_FIELD_ASIDE = re.compile(r"[ ]?\((?i:please print|print(?:ed)?|optional|required|(?:first|middle|last|name|and|[ ,/])+|if known|if any)\)$")
_FIELD_TITLE = re.compile(r"(?i:dr|mr|mrs|ms|miss|mx|prof|doctor)\.?[ \t]+")
_FIELD_KIN = re.compile(r"(?i:" + _KIN_WORDS.strip("()?:") + r"|mom|dad|partner|child|guardian|caregiver)s?[ \t]*[,:]?[ \t]+")
# Credentials after a comma end a field's value: "Pharmacist: Lucía Fernández, PharmD." (plan rerun of
# 2026-12-10, DID-OTH-07). Longer forms first, so "PA-C" is not read as "PA".
_FIELD_CREDENTIALS = sorted(
    "MD M.D. DO D.O. NP PA-C PA RN LPN LVN PhD Ph.D. PharmD RPh FNP FNP-C APRN CRNP CNM CRNA DNP DPT PT OT OTR SLP "
    "CCC-SLP RD RDN LCSW LMSW LICSW MSW LPC LMFT PsyD DDS DMD OD DPM DVM DC MBBS MPH MBA BSN MSN FACR FACP FRCPC".split(),
    key=len, reverse=True)
_FIELD_END = re.compile(r"[ \t]{2,}|[ \t]*\(|[ \t]+-[ \t]|\d|@|[;/]|,[ \t]*(?:"
                        + "|".join(re.escape(c) for c in _FIELD_CREDENTIALS) + r")(?![A-Za-z])")
_NAME_FIELDS = ("PATIENT", "PERSON", "DOCTOR")
_CAPITALS_INITIAL = re.compile(rf"([{_UP}][{_UP}'’-]+) [A-Z] ([{_UP}][{_UP}'’-]+)")
_CODE_FIELDS = ("MRN", "SSN", "ACCOUNT", "HEALTH_PLAN", "LICENSE", "ID", "DEVICE", "VEHICLE")


def _fields(text: str):
    """The fields of a text, as `_FIELD.finditer` would give them from every place a field can start.

    The places inside one run of spaces and tabs read the same label, so only the first of them is tried:
    a run of n tabs is read once and not n times (F-37).
    """
    done = tried = -1
    for at in _FIELD_START.finditer(text):
        start = at.start()
        if start < done or start <= tried:
            continue
        m = _FIELD.match(text, start)
        if m:
            done = m.end()
            yield m
        else:
            tried = _GAP.match(text, start).end()


def field_hits(text: str) -> list[tuple[int, int, str, float]]:
    """Values of fields whose label names a person or a record number, in any casing."""
    from contracts.tables import field_category, name_shaped

    from .taxonomy import drug_like

    out = []
    for m in _fields(text):
        category, sure = field_category(_FIELD_ASIDE.sub("", m.group("label")))
        if category is None:
            continue
        start, rest = m.start("rest"), m.group("rest")
        if category in _CODE_FIELDS:
            token = re.match(r"#?[ \t]*([A-Za-z0-9][A-Za-z0-9-]{3,30})", rest)
            if token and any(ch.isdigit() for ch in token.group(1)):
                out.append((start + token.start(1), start + token.end(1), category, 0.9))
            continue
        if category not in _NAME_FIELDS:
            continue
        lead = 0
        title = _FIELD_TITLE.match(rest)
        if title:
            lead = title.end()
        kin = _FIELD_KIN.match(rest, lead)
        if kin:
            lead = kin.end()
        end = _FIELD_END.search(rest, lead)
        stop = end.start() if end else len(rest)
        while end and end.group()[:1].isdigit() and stop > lead and rest[stop - 1].isalnum():
            stop -= 1                               # "Brian Ramirez, DEA AP4034024": not the letters of the number
        value = rest[lead:stop].rstrip(" \t.,")
        colon = value.find(":")
        if colon >= 0:
            # "Harriet Vance MRN: 7730215": the words right before the next colon are the next label
            head = value[:colon].split()
            cut = next((n for n in range(1, min(3, len(head)) + 1) if _next_label(" ".join(head[-n:]))), None)
            if cut is None or cut >= len(head):
                continue
            kept = " ".join(head[:-cut])
            if not value.startswith(kept):
                continue
            value = kept
            stop = lead + len(kept)
        parts = [p.strip() for p in value.split(",")]
        if len(parts) > 1 and _next_label(parts[1].split()[0] if parts[1] else ""):
            parts = [*parts[:1], "", ""]            # "Brian Ramirez, DEA"
        if len(parts) == 2 and all(name_shaped(p) and len(p.split()) <= 2 for p in parts) and not (
                value.islower() and any(_no_name(w) and w not in COMMON_WORDS for p in parts for w in p.split())):
            pass                                    # "Turner, Grace": surname first; "heart disease, lupus" is none
        elif len(parts) > 1:
            value = parts[0]
            stop = lead + len(value)
        whole_field = not rest[lead + len(value):stop].strip(" \t.,:")
        # "Employee name: Shabnam B. Do": a small word written as a surname after a given name
        named = _SMALL_SURNAME.fullmatch(value) if sure else None
        if category == "PATIENT" and (m := _CAPITALS_INITIAL.fullmatch(value)) and not any(_no_name(w) and w.lower() not in COMMON_WORDS for w in m.groups()):
            out.append((start + lead, start + lead + len(value), category, 0.86))     # "KAREN A MAY"; "NEEDS A REFILL" is none
            continue
        if not value or not name_shaped(named.group(1) if named else value) or (len(value.split()) == 1 and drug_like(value)):
            continue
        words = (named.group(1) if named else value).replace(",", " ").split()
        if value != value.lower():
            # "Doctor: Good morning, Ana", "Nurse: Maria from ICU": the words written as a name, if any
            run = name_run(text, start + lead, start + lead + len(value))
            tail = [w for w in words[1:] if w.islower() and w.strip(".") not in PARTICLES]
            if tail and (run is None or text[run[1]:run[1] + 1].isspace() and words[0].lower() in COMMON_WORDS):
                continue
        if not sure:
            # "Patient: will return Friday", "PATIENT: EDUCATION PROVIDED": a weak label's value must be the
            # whole field and none of its words a verb or another stop word (a given name such as "will" may
            # come first: "Patient: will walker").
            from .context import GIVEN_WORD_NAMES

            first_ok = (words[0].lower() not in _FIELD_STOP or (words[0].lower() in GIVEN_WORD_NAMES and len(words) > 1)) \
                and not (len(words) == 1 and words[0].lower() in _ONE_WORD_STOP)
            if not whole_field or not first_ok or _stopped(words):
                continue
        elif _stopped(words):
            continue
        out.append((start + lead, start + lead + len(value), category, 0.9 if sure else 0.86))
    return out


def _stopped(words: list[str]) -> bool:
    """Whether a word after the first shows that a field's value is no name. An initial ("Karen A Kowalski") shows nothing,
    and neither does a last word that is a surname too: no sentence ends with "may" ("KAREN MAY", "John Will")."""
    capitals = all(w.isupper() for w in words)
    for n, word in enumerate(words[1:], 1):
        last = n == len(words) - 1
        if word.lower() in _FIELD_STOP and not (last and word[:1].isupper() and word.lower() in COMMON_WORDS
                                                or not last and len(word) == 1 and word.isupper() and not capitals):
            return True
    return False


_FIELD_STOP = (frozenset(_LOWER_NAME_STOP.split("|")) - {"see"}) | frozenset(
    "provided information instructions summary notes demographics identification copy portal visit care plan status "
    "new established history consent".split())


# One word after a weak label that judges, not names: "Historian: good", "Informant: poor".
_ONE_WORD_STOP = frozenset("good fair poor limited adequate intact excellent variable".split())


def _next_label(words: str) -> bool:
    """Words that are a field label of their own ("MRN", "DOB", "Phone", "Date of birth")."""
    from contracts.tables import field_category, known_header

    return known_header(words) or field_category(words)[0] is not None


def context_name_hits(text: str) -> list[tuple[int, int, str, float]]:
    """Given names that are ordinary words, where the words around them show a person (deid/context.py):
    "SUMMER REPORTS LESS PAIN", "Spoke with Will about", "Hope is a 61 yo", "Will's mother called". The
    models often miss them in a note written in capitals. Written in lower case outside a capitals line,
    such a name is only asked about."""
    from .context import GIVEN_WORD_NAMES, _next, _surname_like, caps_line, person_after, person_before

    out = []
    for m in _GIVEN_WORD.finditer(text):
        word = m.group(0)
        if word.lower() not in GIVEN_WORD_NAMES:
            continue
        caps = caps_line(text, m.start())
        written = word[:1].isupper() and (caps or not word.isupper() or len(word) <= 3)
        end = person_after(text, m.start(), m.end()) if (written or caps) else None
        if end is None:
            if not person_before(text, m.start(), m.end()):
                continue
            end = m.end()
            nxt = _next(text, end)
            if nxt is not None and _surname_like(nxt.group(0), caps):
                after = _next(text, nxt.end())
                if after is None or after.group(0).lower() in ("about", "at", "and", "to", "on", "in", "for", "by"):
                    end = nxt.end()                  # "spoke with Patience Good about"
        out.append((m.start(), end, "PERSON", 0.86 if (written or caps) else 0.2))
    return out


_GIVEN_WORD = re.compile(r"(?<![\w'’-])[^\W\d_]+(?![\w-])")


def _cells(line: str, sep: str) -> list[tuple[int, int]]:
    """Offsets of the cells of one line of a pasted table, quotes respected."""
    if sep == "  ":                                          # columns set apart by spaces
        out, at = [], 0
        for gap in re.finditer(r"[ ]{2,}", line):
            if gap.start() > at:
                out.append((at, gap.start()))
            at = gap.end()
        return [*out, (at, len(line))] if at < len(line) else out
    out, quoted, begin = [], False, 0
    for offset, ch in enumerate(line + sep):
        if ch == '"':
            quoted = not quoted
        elif ch == sep and not quoted:
            out.append((begin, offset))
            begin = offset + 1
    return out


def _is_header(line: str) -> tuple[str, list[tuple[int, int]]] | None:
    """The separator and cells of a line that can head a pasted table: two or more labels and no digit."""
    if not line.strip() or any(ch.isdigit() for ch in line):
        return None
    sep = next((d for d in ("\t", "|", ",", ";") if line.count(d) >= 1), "  " if re.search(r"\S[ ]{2,}\S", line) else None)
    cells = _cells(line, sep) if sep else []
    return (sep, cells) if len(cells) >= 2 else None


def table_hits(text: str) -> list[tuple[int, int, str]]:
    """(start, end, entity) for the cells of identifier columns in a table pasted as text: record numbers by
    the header alone, people by the header, the other columns and the values (contracts.tables)."""
    from contracts.tables import column_categories, name_shaped

    lines, pos, starts, out = text.split("\n"), 0, [], []
    for line in lines:
        starts.append(pos)
        pos += len(line) + 1
    i = 0
    while i < len(lines):
        found = _is_header(lines[i])
        if found is None:
            i += 1
            continue
        sep, spans = found
        headers = [lines[i][a:b].strip().strip('"') for a, b in spans]
        rows = []
        j = i + 1
        while j < len(lines) and lines[j].strip():
            cells = _cells(lines[j], sep)
            if len(cells) != len(headers):
                break
            rows.append((j, cells))
            j += 1
        kinds = [next((ent for rx, ent in _TABLE_COLUMNS if rx.match(h)), None) for h in headers]
        columns = {c: [lines[r][slice(*cells[c])].strip(' "') for r, cells in rows] for c in range(len(headers))}
        for c, header in enumerate(headers):
            if rows and _TABLE_SUBJECT.match(header) and all(_SUBJECT_CODE.fullmatch(v) for v in columns[c]):
                kinds[c] = "ID"
        people = column_categories(headers, columns) if rows else {}
        for r, cells in rows:
            for c, (a, b) in enumerate(cells):
                raw = lines[r][a:b]
                value = raw.strip(' "')
                at = starts[r] + a + len(raw) - len(raw.lstrip(' "'))
                if kinds[c] and any(ch.isdigit() for ch in value) and _TABLE_CELL.fullmatch(value):
                    out.append((at, at + len(value), kinds[c]))
                elif sep != "," and people.get(c) in _NAME_FIELDS and name_shaped(value):
                    out.append((at, at + len(value), people[c]))
        i = j
    return out


class ClinicalRegexRecognizer(EntityRecognizer):
    """Deterministic recognizers for structured PHI found in clinical text."""

    def __init__(self) -> None:
        self._rules = Rules(p for _, p, _ in _PATTERNS)
        super().__init__(supported_entities=list(CANONICAL), name="ClinicalRegex",
                         supported_language="en")

    def load(self) -> None:  # nothing to load
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        """Each place and type once, with its best score: several rules can find the same value."""
        best: dict[tuple[int, int, str], RecognizerResult] = {}
        found = self._found(text, entities)
        for offset, lead, line in mended_lines(text):    # "Dr. 0kafor", "DOB O7/11/1952": what the damage hid
            for r in self._found(line, entities):
                if r.start >= lead and text[offset + r.start:offset + r.end] != line[r.start:r.end]:
                    r.start, r.end = r.start + offset, r.end + offset
                    found.append(r)
        for r in found:
            key = (r.start, r.end, r.entity_type)
            if key not in best or r.score > best[key].score:
                best[key] = r
        return list(best.values())

    def _found(self, text, entities) -> list[RecognizerResult]:
        out: list[RecognizerResult] = []
        for start, end, ent in table_hits(text):
            if not entities or ent in entities:
                out.append(RecognizerResult(
                    entity_type=ent, start=start, end=end, score=0.95,
                    analysis_explanation=AnalysisExplanation(recognizer=self.name, original_score=0.95,
                                                             pattern_name=ent, pattern="table column"),
                    recognition_metadata={"recognizer_name": self.name, "engine": "rules"}))
        for start, end, ent, score in context_name_hits(text):
            if not entities or ent in entities:
                out.append(RecognizerResult(
                    entity_type=ent, start=start, end=end, score=score,
                    analysis_explanation=AnalysisExplanation(recognizer=self.name, original_score=score,
                                                             pattern_name=ent, pattern="person by context"),
                    recognition_metadata={"recognizer_name": self.name, "engine": "rules"}))
        for start, end, ent, score in chart_hits(text):
            if not entities or ent in entities:
                out.append(RecognizerResult(
                    entity_type=ent, start=start, end=end, score=score,
                    analysis_explanation=AnalysisExplanation(recognizer=self.name, original_score=score,
                                                             pattern_name=ent, pattern="labelled field"   # "dr pettway": the title
                                                             if text[start:end].islower() and score >= 0.8 else "chart pattern"),
                    recognition_metadata={"recognizer_name": self.name, "engine": "rules"}))
        for start, end, ent, score in field_hits(text):
            if not entities or ent in entities:
                out.append(RecognizerResult(
                    entity_type=ent, start=start, end=end, score=score,
                    analysis_explanation=AnalysisExplanation(recognizer=self.name, original_score=score,
                                                             pattern_name=ent, pattern="labelled field"),
                    recognition_metadata={"recognizer_name": self.name, "engine": "rules"}))
        for number, m in self._rules.matches(text):
            entity, _, score = _PATTERNS[number]
            rx = m.re
            if "v" in rx.groupindex and m.group("v") is not None:
                start, end = m.span("v")
            else:
                start, end = m.span()
            ent = entity
            if ent is None:
                if "t" in rx.groupindex:
                    ent = "DOCTOR" if m.group("t") == "Dr" else "PERSON"
                else:
                    ent = "FAX" if _FAX_CTX.search(text[max(0, start - 20):start]) else "PHONE"
            value = text[start:end]
            if ent == "CITY" and _NOT_A_CITY.match(text, end, m.end()) and not _ZIP_AFTER.match(text, m.end()):
                continue                        # "Member ID": a label, not a city in Idaho
            if ent == "HOSPITAL":
                head = _FACILITY_SUFFIX.sub("", value).replace("St.", "").split()
                if not head or all(w.lower() in _FACILITY_COMMON for w in head):
                    continue
            if ent == "PERSON" and score < 0.3:
                line_start = text.rfind("\n", 0, start) + 1
                line_end = text.find("\n", end)
                line = text[line_start: line_end if line_end >= 0 else len(text)]
                if _FAMILY_HISTORY_LINE.search(line):
                    continue
            trail = _DOCTOR_TRAIL.search(value)
            if trail:
                end = start + trail.start()
            if end <= start or (entities and ent not in entities):
                continue
            out.append(RecognizerResult(
                entity_type=ent, start=start, end=end, score=score,
                analysis_explanation=AnalysisExplanation(
                    recognizer=self.name, original_score=score,
                    pattern_name=ent, pattern=rx.pattern[:60]),
                recognition_metadata={"recognizer_name": self.name, "engine": "rules"},
            ))
        return out


# ---------------------------------------------------------------------------
# Web addresses in linear time (SEC-10)
# ---------------------------------------------------------------------------
def _presidio_tlds() -> frozenset[str]:
    """The domain endings Presidio's URL recognizer knows, read from its own pattern."""
    from presidio_analyzer.predefined_recognizers import UrlRecognizer

    return frozenset(re.findall(r"\(\?:([a-z0-9\-]+)\)", UrlRecognizer().patterns[0].regex))


_URL_SCHEME = re.compile(r"(?i)\bhttps?://[^\s<>\"'()\[\]{}|\\^`]{1,2048}")
# A domain may start only where no letter, digit, dot, hyphen or @ comes before it, so a long run such as
# "a.a.a." has one starting point, not one at each character (Presidio's pattern tries all of them, each
# with up to 253 characters and 675 endings: about 1 ms per character).
_URL_DOMAIN = re.compile(r"(?i)(?<![\w@.\-/])((?:www\d{0,3}\.)?(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.){1,8}"
                         r"([a-z]{2,24}))(?![\w\-])(?:/[^\s()<>\"']{0,2048})?")
_URL_TRAIL = ".,;:!?)]}'\""


class SafeUrlRecognizer(EntityRecognizer):
    """Web addresses, with or without a scheme, ending in a domain Presidio's URL recognizer knows. Same
    scores as Presidio's (0.6 with a scheme, 0.5 without), in time linear in the length of the text."""

    def __init__(self) -> None:
        self._tlds = _presidio_tlds()
        super().__init__(supported_entities=["URL"], name="SafeUrlRecognizer", supported_language="en")

    def load(self) -> None:  # nothing to load
        pass

    def analyze(self, text, entities, nlp_artifacts=None):
        if entities and "URL" not in entities:
            return []
        out, taken = [], []
        for m in _URL_SCHEME.finditer(text):
            start, end = m.start(), m.end()
            while end > start and text[end - 1] in _URL_TRAIL:
                end -= 1
            if "." in text[start:end]:
                out.append(self._result(start, end, 0.6))
                taken.append((start, end))
        for m in _URL_DOMAIN.finditer(text):
            if m.group(2).lower() not in self._tlds or any(a <= m.start() < b for a, b in taken):
                continue
            start, end = m.start(), m.end()
            while end > start and text[end - 1] in _URL_TRAIL:
                end -= 1
            out.append(self._result(start, end, 0.5))
        return out

    def _result(self, start: int, end: int, score: float) -> RecognizerResult:
        return RecognizerResult(entity_type="URL", start=start, end=end, score=score,
                                analysis_explanation=AnalysisExplanation(recognizer=self.name, original_score=score,
                                                                         pattern_name="URL", pattern="web address"),
                                recognition_metadata={"recognizer_name": self.name, "engine": "rules"})


# ---------------------------------------------------------------------------
# GLiNER-family recognizers
# ---------------------------------------------------------------------------


@lru_cache(maxsize=4)
def _load_gliner2(model_id: str):
    from gliner2 import GLiNER2
    log.info("Loading GLiNER2 model %s", model_id)
    return GLiNER2.from_pretrained(model_id)


@lru_cache(maxsize=4)
def _load_gliner(model_id: str):
    from gliner import GLiNER
    log.info("Loading GLiNER model %s", model_id)
    return GLiNER.from_pretrained(model_id)


class _ChunkedModelRecognizer(EntityRecognizer):
    engine = "model"

    def __init__(self, model_id: str, threshold: float, labels: dict[str, str] | None = None,
                 max_chars: int = 1000):
        self.model_id = model_id
        self.threshold = threshold
        self.labels = labels or GLINER_LABELS
        self.max_chars = max_chars
        super().__init__(supported_entities=list(CANONICAL), name=self.__class__.__name__,
                         supported_language="en")

    def _predict(self, chunk: str) -> Iterable[tuple[int, int, str, float]]:
        raise NotImplementedError

    def analyze(self, text, entities, nlp_artifacts=None):
        out: list[RecognizerResult] = []
        for offset, chunk in chunk_text(text, self.max_chars):
            if not chunk.strip():
                continue
            for s, e, label, score in self._predict(chunk):
                if label == "__error__":
                    out.append(RecognizerResult(
                        entity_type="DETECTOR_ERROR", start=offset, end=offset, score=1.0,
                        recognition_metadata={"recognizer_name": self.name, "engine": self.engine}))
                    continue
                if 0 <= s < len(chunk) and e == len(chunk) + 1:
                    # GLiNER2 places the end of an entity that ends the text one past it
                    # ("Mon, 7 Dec" alone on a line). Only that one character is trimmed (D-40).
                    e = len(chunk)
                if not (0 <= s < e <= len(chunk)):
                    out.append(RecognizerResult(
                        entity_type="DETECTOR_ERROR", start=offset, end=offset, score=1.0,
                        recognition_metadata={"recognizer_name": self.name, "engine": self.engine}))
                    continue
                ent = self.labels.get(label) or to_canonical(label)
                if ent is None or (entities and ent not in entities):
                    continue
                out.append(RecognizerResult(
                    entity_type=ent, start=offset + s, end=offset + e, score=float(score),
                    analysis_explanation=AnalysisExplanation(
                        recognizer=self.name, original_score=float(score),
                        textual_explanation=f"{self.model_id}: '{label}'"),
                    recognition_metadata={"recognizer_name": self.name, "engine": self.engine},
                ))
        return out


class Gliner2Recognizer(_ChunkedModelRecognizer):
    """Fastino GLiNER2-PII. Local CPU inference, Apache-2.0."""

    engine = "gliner2"

    def __init__(self, model_id: str | None = None, threshold: float = 0.3, **kw):
        # A local directory only: DEID_GLINER2_MODEL, or gliner2/ in DEID_MODELS_DIR (SEC-2).
        super().__init__(model_id or model_path("gliner2"), threshold, **kw)

    def load(self) -> None:
        verify_model_dir(self.model_id)
        self.model = _load_gliner2(self.model_id)

    def _predict(self, chunk):
        res = self.model.extract_entities(chunk, list(self.labels), threshold=self.threshold,
                                          include_spans=True, include_confidence=True)
        for label, items in (res.get("entities") or {}).items():
            for it in items:
                if isinstance(it, dict) and it.get("start") is not None:
                    yield it["start"], it["end"], label, it.get("confidence", 1.0)


class NvidiaGlinerRecognizer(_ChunkedModelRecognizer):
    """NVIDIA GLiNER-PII via the `gliner` library. NVIDIA Open Model License."""

    engine = "nvidia"

    def __init__(self, model_id: str | None = None, threshold: float = 0.3, **kw):
        super().__init__(model_id or model_path("nvidia"), threshold, **kw)

    def load(self) -> None:
        verify_model_dir(self.model_id)
        self.model = _load_gliner(self.model_id)

    def _predict(self, chunk):
        for p in self.model.predict_entities(chunk, list(self.labels), threshold=self.threshold):
            yield p["start"], p["end"], p["label"], p["score"]


_CONTROLS = re.compile(r"[\x00-\x08\x0e-\x1f\x7f]")
_LONG_RUN = re.compile(r"(.)\1{49}(?=\1)", re.S)             # the library refuses a run of more than 100
_REPEATED_SIGN = re.compile(r"([^\w\s])\1+")
_SIGN = re.compile(r"[^\w\s]")


def accepted_by_openmed(text: str) -> str:
    """
    A copy of a text, letter for letter in the same places, that OpenMed's library reads. It refuses a text
    with a long run of one character, more than half punctuation or control characters, and a refusal
    blocks the whole file (R4.6): a signature line, dot leaders, "BP: --/--". Only signs and spaces give
    way, the repeated ones first; the rules and GLiNER2 read the text as it is.
    """
    def crowded(value: str) -> bool:
        value = value.strip()
        return 2 * len(_SIGN.findall(value)) > len(value)

    text = _CONTROLS.sub(" ", text)
    text = _LONG_RUN.sub(lambda m: m.group()[:-1] + ("\n" if m.group(1) == " " else " "), text)
    if crowded(text):
        text = _REPEATED_SIGN.sub(lambda m: m.group(1) + " " * (len(m.group()) - 1), text)
    return _SIGN.sub(" ", text) if crowded(text) else text


_CODE = re.compile(r"(?<=[A-Z_])-[0-9A-HJKMNP-TV-Z]{6}(?=\])")


def without_codes(text: str) -> tuple[str, Callable[[int], int]]:
    """
    The text with each code as its type alone, "[PATIENT-7K3Q9F]" as "[PATIENT]", and where a position of it
    is in the text. The letters of a code are random: read by the model, they decided whether a name beside
    them was found, so the same file could ask one thing today and another tomorrow. With the type alone the second
    check found 97.2% of 900 identifiers left in 300 shared texts, with codes 96.4% (D-59).
    """
    cuts, out, at = [], [], 0
    for m in _CODE.finditer(text):
        out.append(text[at:m.start()])
        at = m.end()
        cuts.append(m.start() - 7 * len(cuts))
    out.append(text[at:])
    return "".join(out), lambda position: position + 7 * bisect.bisect_right(cuts, position)


class OpenMedRecognizer(_ChunkedModelRecognizer):
    """OpenMed clinical PII model (OpenMed-PII-SuperClinical family), Apache-2.0.

    Runs fully locally from DEID_OPENMED_MODEL or openmed/ in DEID_MODELS_DIR; OPENMED_OFFLINE=1
    is always set, so the SDK refuses network access. Each returned span is checked
    against the chunk text, and spans whose offsets do not match their text are dropped
    (and counted) rather than trusted.
    """

    engine = "openmed"

    def __init__(self, model_id: str | None = None, threshold: float = 0.3, **kw):
        model_id = model_id or model_path("openmed")
        kw.setdefault("labels", {k: v for k, v in OPENMED_MAP.items() if v is not None})
        self.offset_mismatches = 0
        super().__init__(model_id, threshold, **kw)

    def load(self) -> None:
        # Presidio calls load() from the constructor and the pipeline calls it again; warm up once.
        if getattr(self, "_extract", None) is not None:
            return
        import functools
        verify_model_dir(self.model_id)          # local directory with matching SHA-256 manifest (SEC-2)
        from openmed import ModelLoader, extract_pii
        # The model directory must also carry OpenMed's own integrity sidecar (written by
        # scripts/fetch_models.py). OpenMed itself only warns when it is missing; refuse instead.
        from openmed.core.model_integrity import verify_artifact_manifest
        sidecar = os.path.join(self.model_id, ".openmed-integrity.json")
        if not os.path.isfile(sidecar):
            raise RuntimeError(f"OpenMed model at {self.model_id} has no integrity manifest; refusing to load")
        verify_artifact_manifest(sidecar)
        # One shared loader keeps the warmed pipeline; without it OpenMed rebuilds the model
        # on every call (observed in the container: weights reloaded per note).
        self._loader = ModelLoader()
        self._extract = functools.partial(extract_pii, loader=self._loader)
        self._extract("Warm-up text.", model_name=self.model_id, confidence_threshold=0.99)

    def _predict(self, chunk):
        # OpenMed 3.1.0 reports offsets relative to the chunk with leading whitespace removed
        # (verified), and e.text holds the true entity text. Re-anchor every entity on the
        # original chunk and verify it; an entity that cannot be located is reported as a
        # detector error, which sends the note to review instead of being silently dropped.
        chunk, back = without_codes(accepted_by_openmed(chunk))
        if not chunk.strip():
            return                               # nothing but signs: no word for the model to read
        lead = len(chunk) - len(chunk.lstrip())
        res = self._extract(chunk, model_name=self.model_id, confidence_threshold=self.threshold,
                            preserve_whitespace=False)
        for e in res.entities:
            if e.label not in OPENMED_MAP or OPENMED_MAP[e.label] is None:
                continue
            want = (e.text or "").strip()
            if e.start is None or not want:
                yield 0, 0, "__error__", 1.0
                continue
            s = e.start + lead
            if chunk[s:s + len(want)] != want:
                window = chunk.find(want, max(0, s - 32), min(len(chunk), s + len(want) + 32))
                s = window if window >= 0 else chunk.find(want)
            if s < 0:
                self.offset_mismatches += 1
                yield 0, 0, "__error__", 1.0
                continue
            yield back(s), back(s + len(want) - 1) + 1, e.label, e.confidence


ENGINE_BUILDERS: dict[str, Callable[..., EntityRecognizer]] = {
    "gliner2": lambda threshold: Gliner2Recognizer(threshold=threshold),
    "nvidia": lambda threshold: NvidiaGlinerRecognizer(threshold=threshold),
    "openmed": lambda threshold: OpenMedRecognizer(threshold=threshold),
}
