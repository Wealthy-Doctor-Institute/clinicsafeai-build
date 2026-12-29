"""What proves that a detector's finding names nobody (D-59, R4.4, R4.5).

A finding is left as written only when the text itself proves it harmless: every word of it belongs to a closed
clinical vocabulary and is nobody's name and no place, or the words around it use it clinically (a medicine
with its dose, a maker with its device, a time of day after "at"). Whatever only looks clinical is held: the
reviewer is asked. A word that is a name or a town too, a number without a unit, a short word in capitals and
a place never count as proof by themselves.

`name_verdict`, `place_verdict`, `number_verdict`, `date_verdict` and `street_verdict` each give FOUND (treat it
as an identifier), HELD (ask) or HARMLESS (leave it). Measurements, scores and eponyms are ranges of clinical
text: `deid.precision.clinical_ranges` for the proven ones, `doubtful_ranges` for those to ask about.
"""

from __future__ import annotations

import re

from contracts.tables import BY_HEADER, field_label_before, normalize_header

from .chart_patterns import KIN
from .context import FUNCTION_WORDS, PERSON_VERBS, person_context, word_use
from .eponyms import EPONYM_NOUNS
from .names import initials_context
from .precision import SCALE_TOTALS, chart_word, everyday_word, score_of
from .taxonomy import CLINICAL_TERMS, COUNTRIES, PAYER_NAMES, drug_like
from .vocabulary import (ACRONYMS, CREDENTIAL, CREDENTIAL_ALONE, CREDENTIALS_ONLY, FINDINGS, GENERIC_WORDS, MAKERS, MEDICINES, NAMESAKES,
                         PRODUCTS, ROLE_ACRONYMS, SOCIETY, SURNAME_ACRONYMS)

FOUND, HELD, HARMLESS = "", "held", "harmless"

_WORDS = re.compile(r"[^\W_]+(?:[-'’&/][^\W_]+)*")
_TITLE_BEFORE = re.compile(r"(?i)\b(?:drs?|mrs?|ms|miss|mx|prof|doctor)\.?[ \t]*$")
_CREDENTIAL_NAMES = re.compile(CREDENTIAL_ALONE + r"(?:[\s,/&]+" + CREDENTIAL + r")*")
_CLINICAL_WORDS = frozenset(w.lower() for t in CLINICAL_TERMS for w in t.split() if len(w) > 3)
# What a medicine has after it and before it.
_DOSE_AFTER = re.compile(r"(?i)[ \t]*(?:\d+(?:\.\d+)?[ ]?(?:mg|mcg|units?|g|ml|%|meq|iu|puffs?|tabs?|caps?|gtts?)\b|x[ ]?\d|inj(?:ection|ected)?\b|iv\b|im\b|po\b|sc\b|sq\b|"
                         r"subq\b|bid\b|tid\b|qid\b|qd\b|qhs\b|prn\b|q\d|gtt\b|drip\b|taper\b|infusions?\b)")
_TAKEN_BEFORE = re.compile(r"(?:\b(?:taking|takes|failed|allergic to|started on|trial of|refill of|dose of|skipping|tolerating|[Dd]esires|resume|continue|stop|start|hold)|(?:^|[.;:\n][ ]?)On)[ ]$")
_SCALE_AFTER = re.compile(r"(?:[ ][A-Z][a-z]+)?[ ](?i:" + EPONYM_NOUNS + r")\b")
_EMPLOYED = re.compile(r"(?i)\b(?:works?|worked|working|employed|employee|employer|retired|job|hired|laid off|occupation)\b[^.\n;]{0,20}$")
_LOCATED = re.compile(r"(?i)\b(?:at|from|to|in|near|of|outside)[ \t]*:?[ \t]+(?:the[ \t]+)?$")
_SMALL_PLACE_BEFORE = re.compile(r"(?i)(?:\b(?:at|from|near|to|town of|city of|(?:lives?|lived|living|resides?|born|raised|moved|family|friends|home|house)[ ]in)[ \t]+(?:the[ \t]+)?)$")
_ORIGIN = re.compile(r"(?i)\b(?:(?:came|comes|coming|emigrated|immigrated|arrived|originally|refugee|returned|returning|back|adopted|deported|flew|flight)[^.;\n]{0,14}[ ]from|"
                     r"(?:trip|travel(?:s|ed|led|ing)?|flew|flight|deployed|vacation(?:ed)?|holiday|honeymoon|served|tour|stationed|citizen|native)[^.;\n]{0,14}[ ](?:to|in|of)|visited|visiting)[ \t]+$")
_LIVING = re.compile(r"(?i)\b(?:lives?|lived|living|resides?|residing|home|house)[ ]in[ \t]+$")
_DEVICE_NEAR = re.compile(r"(?i)\b(?:pump|pacemaker|leads?|generator|magnet|scanner|tesla|\d(?:\.\d)?T|ct|mri|mask|cpap|bipap|apap|vaccine|dose|lot|stent|valve|implants?|monitor|meter|sensor|catheter|mesh|sutures?|"
                          r"model|s/n|serial|system|ventilator|insulin|hearing|lens|knee|hip|cup|stem|screws?|plate|anchor|device|icd|laser|transducer|probe|kit|test strips)\b")
_PAYER_NEAR = re.compile(r"(?i)\b(?:insurance|insured|insurer|ins|health plan|subscriber|coverage|covered|payer|ppo|hmo|epo|denied|denial|denies|authori[sz](?:ation|ed)|auth|claims?|copay|deductible|"
                         r"formulary|medicare|medicaid|advantage|benefits?|appeals?|approv(?:ed|al)|peer[- ]to[- ]peer|p2p|member id|policy)\b")
_PLAN_WORDS = re.compile(r"(?i)(?:[ ](?:ppo|hmo|epo|pos|advantage|gold|silver|bronze|plan|insurance))+$")
_PAYERS_ONLY = PAYER_NAMES - {"oscar", "molina", "kaiser", "kaiser permanente", "magellan", "clover", "geisinger", "tufts", "anthem", "alignment", "devoted"}
_PROGRAMS = frozenset({"medicaid", "medicare", "medi-cal", "tricare", "champva", "chip", "hipaa", "obamacare"})
# "Family Health Center" is what many facilities are called, "Wound Care Clinic" a department.
_FACILITY_BY_KIND = re.compile(r"(?i)(?:family|general|health|medical|total|access|integrated|advanced|occupational|physicians|specialty|surgical|pediatric)\b.*\b"
                               r"(?:cent(?:er|re)|clinics?|hospital|group|associates|practice|physicians|plus|specialists)")
_ACRONYM = re.compile(r"[A-Z][A-Z0-9&/-]{1,7}s?")
_PROVINCE_CODES = frozenset("AB BC MB NB NL NS NT NU ON PE QC SK YT NSW VIC QLD TAS ACT".split())
_SIDES = re.compile(r"(?:left|right|bilateral|anterior|posterior|proximal|distal|medial|lateral|upper|lower|mid)[ ][a-z ]+$")


def small_letters_near(text: str, position: int) -> bool:
    """The line is not written in capitals, so a word in capitals is an abbreviation."""
    line = max(text.rfind("\n", 0, position) + 1, position - 600)
    stop = text.find("\n", position, position + 600)
    return any(ch.islower() for ch in text[line:stop if stop >= 0 else position + 600])


def written_with_capitals(text: str, position: int) -> bool:
    """The line around `position` starts with a capital: its writer uses them, so a town would have one."""
    line = text.rfind("\n", 0, position) + 1
    first = next((ch for ch in text[line:line + 200] if ch.isalpha()), "")
    return first.isupper()


_DOSE_WORD = re.compile(r"(?i)m?c?g|m?l|units?|meq|iv|im|po|sc|sq|subq|bid|tid|qid|qd|qhs|qam|qpm|prn|daily|weekly|monthly|tabs?|caps?|puffs?|gtts?|neb|inh|c?gy|fx|q\d{1,2}(?:-\d{1,2})?(?:h|hr|hrs|wk|wks|mo|d)|x\d+|\d+(?:mg|mcg|ml|h)")


def plain(word: str) -> bool:
    """A word of a closed clinical vocabulary that is nobody's name and no place: "Radiology", "COPD", "Lantus"."""
    low = word.lower()
    if word in FINDINGS:
        return True                                      # "hand lac", never "Hand"
    if low in NAMESAKES:
        return False
    return (low in GENERIC_WORDS or low in FUNCTION_WORDS or word in ACRONYMS or word[:-1].isupper() and word.rstrip("sS") in ACRONYMS or low in MEDICINES or low in PRODUCTS
            or low in _CLINICAL_WORDS or low in _PROGRAMS or word.islower() and low in PERSON_VERBS or not word.istitle() and _DOSE_WORD.fullmatch(word) is not None or drug_like(low) or word.isdigit() or (len(word) == 1 and not word.isalpha())
            or ("-" in word or "/" in word) and all(plain(part) for part in re.split(r"[-/]", word) if part))


_FIELD_NAME = re.compile(r"[a-z]+(?:_[a-z]+)+")
_FIELD_WORDS = frozenset("first last middle full prior dob ssn mrn dt num nbr".split())


def field_name(value: str) -> bool:
    """The name of a form's own field, no login: "prior_mrn", "patient_first_name"; "rosa_d" and "will_case" are not."""
    return _FIELD_NAME.fullmatch(value) is not None and all(
        part in _FIELD_WORDS or normalize_header(part) in BY_HEADER or plain(part) for part in value.split("_"))


def generic(value: str) -> bool:
    """A name made only of the words departments, services and headings are made of ("Emergency Department",
    "Case Manager"): one of them alone may be a namesake, all of them may not."""
    words = _WORDS.findall(value)
    if not words or not all(plain(w) or w.lower() in GENERIC_WORDS or len(w) == 1 for w in words):
        return False
    return any(plain(w) and w.lower() not in FUNCTION_WORDS and len(w) > 1 and not w.isdigit() for w in words)


_SMALL_LETTER_WORDS = GENERIC_WORDS | FUNCTION_WORDS | PERSON_VERBS | {"hospital", "bill", "facility", "agency", "company", "county", "state", "city", "town", "community", "university", "church"}


def _said_in_small_letters(value: str) -> bool:
    """ "health care proxy", "denied services": ordinary words, whatever name one of them could be with a capital."""
    return value.islower() and all(w in _SMALL_LETTER_WORDS or plain(w) for w in _WORDS.findall(value))


def _all_plain(value: str) -> bool:
    words = _WORDS.findall(value)
    return bool(words) and all(plain(w) for w in words) and any(len(w) > 1 and not w.isdigit() for w in words)


_PERSON_CUE = re.compile(r"(?i)\b(?:by|with|told|asked|called|paged|per|saw|see|sees|for|and|w/)[ \t]+$")
_HURTS = re.compile(r"(?i)[ ](?:knee|hip|hearing|mask|lens)s?[ ](?:pain|aches?|hurts?|sore\w*|stiff\w*|swelling|swollen|worse|better|improv\w+|giving out|loss|instability)\b")
_MADE_BY = re.compile(r"(?i)\b(?:made|manufactured|supplied|marketed|produced|sold|distributed)[ ]by[ ]$")


def _made(text: str, start: int, end: int, words: list[str]) -> bool:
    """A maker's name with its device: a device word close by, and nothing else in the finding but a product, or
    a device word right beside it ("Generator: Medtronic Azure XT", "Siemens 1.5T magnet")."""
    before, after = text[max(0, start - 40):start], text[end:end + 40]
    if _LOCATED.search(before) or _TITLE_BEFORE.search(before) or _PERSON_CUE.search(before) and not _MADE_BY.search(before):
        return False                                     # "Pump site changed by Abbott"
    beside = _DEVICE_BESIDE.search(before) or re.match(r",?[ ]*(?:(?i:model|s/n|serial)\b|\d(?:\.\d)?T\b)", after)
    # In the same phrase, and no knee that hurts: "Siemens, insulin teaching done", "Zimmer knee pain".
    near = _DEVICE_NEAR.search(re.split(r"[,;.\n]", before)[-1] + " " + re.split(r"[,;.\n]", after)[0])
    return bool(beside or near and not _HURTS.match(after) and all(plain(w) for w in words[1:]))


_DEVICE_BESIDE = re.compile(r"(?i)\b(?:generator|leads?|pump|device|implant|mask|cpap|bipap|scanner|magnet|valve|stent|pacemaker|icd|meter|monitor|vaccine|lens|cup|stem|machine|ventilator)[ \t]*[:(-]?[ \t]*$")


def _is_medicine(words: list[str]) -> bool:
    """A medicine nobody is called after, with nothing capitalised behind it that is not clinical: "Metoprolol succ ER 50"."""
    low = words[0].lower()
    return plain(words[0]) and (low in MEDICINES or drug_like(low)) and all(plain(w) or w.islower() for w in words[1:])


_HANDED = re.compile(r"(?i)\b(?:consent(?:ed)?[ ]by|hand-?off[ ]to|report[ ]to|letter[ ]from|consult[ ]from|note[ ]from|(?:seen|reviewed|discussed|signed|cosigned|witnessed|verified|checked|accompanied|brought(?: in)?|driven)"
                     r"[ ](?:with|by)|d/w|" + KIN + r"|aide|friend|neighbou?r|sitter|roommate)[ ]$")
_IS_SOMEBODY = re.compile(r"(?i),[ ](?:his|her|the|their|pt'?s|patient'?s)[ ](?:" + KIN + r"|friend|aide|neighbou?r|partner)\b|[ ](?:will|would|can)[ ](?:drive|call|come|bring|pick|sign|stay|visit|help|be here)\b|[ ]here[ ](?:for|with|to)\b|[ ]?:[ ]no[ -]show\b")


def spoken_of(text: str, start: int, end: int) -> bool:
    """The words around a capitalised word treat it as somebody: "Carbo called", "Consented by MI", "RAI, her brother"."""
    return text[start].isupper() and (person_context(text, start, end) or _IS_SOMEBODY.match(text, end) is not None
                                      or _HANDED.search(text[max(0, start - 40):start]) is not None)


_NOBODY = frozenset(("unknown", "none", "n/a", "not listed", "not applicable", "not provided", "not involved", "not known", "anonymous"))


# "New patient", "Est. pt": what a visit is billed as, not a person called New (D-65).
_KIND_OF_PATIENT = re.compile(r"(?i)(?:new|est\.?|estab\.?|established|existing|returning|return|current|former|prior|transfer|walk-?in|"
                              r"referred|telehealth|virtual)[ ]+(?:patients?|pts?)\b")


def _kind_of_patient(text: str, start: int, end: int) -> bool:
    """Whether a finding is such a kind: all of it, or its first word with "patient" right after it."""
    found = _KIND_OF_PATIENT.match(text, start)
    return found is not None and found.end() >= end


def name_verdict(text: str, start: int, end: int) -> str:
    """A model's person: credentials, a department or heading word, a medicine or a product are none."""
    value = text[start:end]
    before = text[max(0, start - 90):start]
    if _TITLE_BEFORE.search(before[-12:]):
        return FOUND
    if _said_in_small_letters(value) and not field_label_before(before):
        return HARMLESS
    if value.lower() in _NOBODY:
        return HARMLESS                                  # "Father: unknown"
    if field_label_before(before) and not (_all_plain(value) and len(value) > 4):
        return FOUND
    if _CREDENTIAL_NAMES.fullmatch(value) or _kind_of_patient(text, start, end):
        return HARMLESS
    words = _WORDS.findall(value)
    if all(w.lower() in FUNCTION_WORDS for w in words):
        return HARMLESS if value.islower() else FOUND    # "w/ me"; "To" and "An" are surnames
    if re.fullmatch(r"[A-Z]{2,3}", value):
        # Two or three capitals may be somebody's initials: an abbreviation only inside a written sentence.
        if value not in ACRONYMS or value.lower() in NAMESAKES:
            return FOUND
        if value in SURNAME_ACRONYMS and not SURNAME_ACRONYMS[value].match(text[end:end + 24]):
            return HELD                                  # "Told NG to stop aspirin"; "NG tube" is one
        inside_text = small_letters_near(text, start) and not initials_context(text, start) and re.search(r"[a-z0-9,/&+]\.?[ \t]*$|^$|[.;:\n][ \t]*$", before) \
            and re.match(r"[ \t]*(?:[a-z0-9,/&+:-]|\.[ \t\n]|$)", text[end:end + 4])
        if inside_text and value not in ROLE_ACRONYMS and spoken_of(text, start, end):
            return HELD                                  # "RAI called about the form", "Consented by MI"
        return HARMLESS if inside_text else HELD
    if len(words) == 1 and words[0].lower() in MEDICINES and spoken_of(text, start, end):
        return HELD                                      # "Savella says it hurts"
    if _all_plain(value) or generic(value):
        return HARMLESS
    if value.islower() and _SIDES.match(value):
        return HARMLESS                                  # 'labeled "left forearm"'
    if words and words[0].lower() in MAKERS and _made(text, start, end, words):
        return HARMLESS                                  # "RA lead: Abbott Tendril"
    if words and _is_medicine(words):
        return HELD if len(words) == 1 and spoken_of(text, start, end) else HARMLESS      # "Carbo called"
    if words and (words[0].lower() in MEDICINES or words[0].lower() in _CLINICAL_WORDS) and all(plain(w) for w in words[1:]):      # "Skyla", "Allegra": names too
        return HARMLESS if _DOSE_AFTER.match(text[end:end + 24]) or _TAKEN_BEFORE.search(before) else HELD
    if len(words) == 1 and words[0].lower() in GENERIC_WORDS:
        return HARMLESS if word_use(text, start, end) and chart_word(text, start, end) else HELD      # "Case manager"; "Case", "Comfort"
    if len(words) == 1 and _DOSE_AFTER.match(text[end:end + 24]):
        return HELD                                      # a word with a dose after it that no list has
    return FOUND


_ANSWER = re.compile(r"[YNMFU](?:[ \t/]+[YNMFU])*")
_ASKED_BEFORE = re.compile(r"(?:\[[ xX✓✔]?\]|\([ xX✓✔]?\)|[☐☑☒□■✓✔]|[:?])[ \t]*(?:[YNMFU][ \t]*/[ \t]*)?$")
_LETTER_OF_A_NAME = re.compile(r"(?i)(?:\b(?:name|initials?|m\.?i\.?|middle)[ \t]*[:?][ \t]*)$")


def answer(text: str, start: int, end: int) -> bool:
    """A letter ticked or written on a form: "[ ] Y [x] N", "( ) M ( ) F", "Interpreter: N". Hidden, it changes what
    the note says. After "Name:" or "Middle initial:" it is a part of a name."""
    before = text[max(0, start - 24):start]
    return bool(_ANSWER.fullmatch(text, start, end) and _ASKED_BEFORE.search(before) and not _LETTER_OF_A_NAME.search(before)
                and not re.match(r"\.?\w|\.[ ]?[A-Z]", text[end:end + 3]))


# What can stand before a name written in lower case in a note that uses capitals: "Spoke with maria", "her son jamal".
NAME_CUE = re.compile(r"(?i)(?:\b(?:with|w/|and|by|from|to|for|see|sees|saw|told|called|per|named|is|pt|patient|dr|mr|mrs|ms|miss|name|nurse|rn|cc|hi|hello|dear|"
                      + KIN + r")(?:'s)?|[:,(@\"“.!?;])[ \t.,:(]*$|^[ \t]*$|\n[ \t]*$")


def place_verdict(text: str, start: int, end: int, kind: str = "ORGANIZATION") -> str:
    """A model's place, facility or employer: a department, a learned society, a public programme, a product or a
    maker's device is none, and neither is an abbreviation charts use."""
    value = text[start:end]
    before, after = text[max(0, start - 90):start], text[end:end + 60]
    if CREDENTIALS_ONLY.fullmatch(value):
        return HARMLESS
    if value.lower() in _NOBODY or value in ACRONYMS and re.search(r"(?:\bw/|\bwith|\bhas|\bhx|\bof)[ ]$", before) and value.lower() not in NAMESAKES and len(value) > 3:
        return HARMLESS                                  # "Father: unknown", "retired, w/ HOCM"
    if _EMPLOYED.search(before[-48:]) or field_label_before(before):
        return FOUND
    words = _WORDS.findall(value)
    if value.lower() in ("north", "south", "east", "west") and re.search(r"(?i)\b(?:unit|floor|ward|nursing station)[ ]?:?[ ]?\d{1,2}[ ]$", before):
        return HARMLESS                                  # "Unit: 4 West"
    if value == "Mobile":
        return HELD                                      # a town and the label of a telephone number
    if everyday_word(text, start, end, kind) or _said_in_small_letters(value) or _SIDES.match(value):
        return HARMLESS                                  # "exam normal", "health care proxy", "left forearm"
    if re.fullmatch(r"[A-Z]{2,3}", value) and (len(value) == 2 and re.match(r"[ ,]+(?:\d{5}|[A-Z]\d[A-Z])\b", after)
                                              or value in _PROVINCE_CODES and (before.endswith(", ") or re.match(r"[ ]+\d{4}\b", after))):
        return HARMLESS                                  # a state or a province, which is kept
    if normalize_header(value) in BY_HEADER and (len(words) > 1 or value.lower() not in NAMESAKES):
        return HARMLESS                                  # the name of a column or a field
    if len(words) == 1 and (value in ACRONYMS - ROLE_ACRONYMS or value.lower() in MEDICINES) and spoken_of(text, start, end):
        return HELD                                      # "Consented by MI"
    if _all_plain(value) or generic(value):
        return HELD if _FACILITY_BY_KIND.match(value) else HARMLESS
    first = words[0].lower() if words else ""
    if words and _is_medicine(words):
        return HARMLESS
    if (first in MEDICINES or first in _CLINICAL_WORDS) and all(plain(w) for w in words[1:]):
        return HARMLESS if _DOSE_AFTER.match(after) or _TAKEN_BEFORE.search(before) else HELD
    if SOCIETY.fullmatch(value):
        return HARMLESS
    plan = _PLAN_WORDS.sub("", value).casefold()
    if plan in PAYER_NAMES:
        told = _PAYER_NEAR.search(before[-30:] + " " + after[:30]) or plan != value.casefold() or plan in _PROGRAMS
        return HARMLESS if told and not (_LOCATED.search(before) and plan not in _PAYERS_ONLY) else HELD
    if first in MAKERS or value.lower() in MAKERS:
        return HARMLESS if _made(text, start, end, words) else HELD if len(words) == 1 else FOUND
    if value.casefold() in COUNTRIES and not re.match(r",?[ \t][A-Z]{2}\b", after):
        # Larger than a state, kept as written; "Lebanon" and "Peru" are towns too.
        known = value.casefold() not in NAMESAKES or _ORIGIN.search(before) and not _LIVING.search(before)
        return HARMLESS if known else HELD
    if value == "Columbia" and re.match(r"(?i)[ ](?:(?:low|moderate|high|no)[ ]risk|suicide|screen|negative|positive)", after):
        return HARMLESS                                  # the suicide severity rating scale
    if value == value.lower() and written_with_capitals(text, start) and any(ch.isalpha() for ch in value):
        return FOUND if _SMALL_PLACE_BEFORE.search(before) else HELD      # "fundus firm": a town would have a capital here
    if len(words) == 1 and first in GENERIC_WORDS:
        return HARMLESS if word_use(text, start, end) and chart_word(text, start, end) else HELD      # "Ward round"; "at the General"
    if _DOSE_AFTER.match(after) or _TAKEN_BEFORE.search(before):
        return HELD                                      # "On Zelnorm.", which no list has
    if not _LOCATED.search(before) and _SCALE_AFTER.match(after):
        return HELD                                      # "Toledo stain", "Harlan screening"
    if _ACRONYM.fullmatch(value) and small_letters_near(text, start) and not _LOCATED.search(before):
        return HELD                                      # "NMES 10 min", "MGH records"
    return FOUND


# -- numbers and dates --------------------------------------------------------------------------------------------------
_CLOCK = re.compile(r"(?:[01]\d|2[0-3])[0-5]\d(?:[ \t]?(?:h|hrs?|hours))?")
_CLOCK_BEFORE = re.compile(r"(?i)(?:\b(?:at|until|till|time|notified|paged|called(?: back)?|given|aware|done|arrived|left|returned|informed|started|stopped|onset|by|since|dose|eta|etd|tod|triage|(?:to|in|at|from)[ ](?:PACU|OR|ICU|ED|ER|SICU|MICU|CT|MRI|L&D|floor|unit|scene|hospital))|@|\d/\d{1,4}|\d{4}[ ]?-|\b(?:next|repeat|recheck|am|pm)[ ](?:bmp|cmp|cbc|abg|vbg|bg|fsbs|labs?|trop(?:onin)?|lactate|inr|ptt|h&h|k|mg|vitals|dose|neuro check))[ \t]*:?[ \t]*$")
_CHECKED_BY = re.compile(r"(?i)\b(?:check(?:ed)?|verified|witnessed|cosigned|signed|scanned|entered|reviewed)[ ]by[ ]$")
_DECIMALS = re.compile(r"\d*\.\d+(?:[ \t]+\d+(?:\.\d+)?)*%?")
_PART_BEFORE = re.compile(r"(?i)\b(?:(?:model|catalog(?:ue)?|version|ver|lot)[ \t]*(?:no\.?|number|#)?|cat[ \t]*(?:no\.?|number|\.|#))[ \t]*[:#]?[ \t]*$")
_ROOM_BEFORE = re.compile(r"(?i)\b(?:room|rm|bed|bay|floor|pod|or|level|size|step|page|over|about|approximately|x)[ \t]*(?:no\.?|number|#)?[ \t]*[:#]?[ \t]*$|~[ ]?$")
_MONEY_BEFORE = re.compile(r"[$€£][ ]?$")
_UNIT_AFTER = re.compile(r"[ ]?(?:mL|L(?![ ]+(?!of\b|over\b|in\b|via\b|per\b|by\b|on\b)[a-z])|IU|mEq|mmHg|[MG]B)(?![\w-])|(?:[gmldx]|cc)(?![\w-])|(?i:[ ]?(?:%|mg|mcg|kg|ml|cc|cm|mm|lbs?|oz|units?|iu|meq|mmhg|gy|cgy|fx|fractions?|bpm|min(?:s|utes)?|hrs?|hours?|days?|wks?|weeks?|mos?|months?|yrs?|years?|times|tabs?|caps?|steps|feet|ft|ms|°|degrees|/hpf|/min|/hr|/day)(?![\w-]))")


# What is counted in tens of thousands; a longer number before "tabs", "MS" or "x" is a record number.
_COUNTED_AFTER = re.compile(r"(?i)[ ]?(?:units?|iu|cfu|copies|cells|colonies|platelets|/[ ]?(?:u|µ|μ|m|c)?[ml]m?3?|per (?:ml|ul|µl|hpf)|mcg|mg|ml|k)(?![\w-])")
_SPELLED_DIGIT = re.compile(r"(?i)\b(?:zero|oh|one|two|three|four|five|six|seven|eight|nine)\b")


def digits(value: str) -> int:
    """How many figures it has, written or spelled out ("four eight five nine two three")."""
    return sum(ch.isdigit() for ch in value) or len(_SPELLED_DIGIT.findall(value))


def number_verdict(text: str, start: int, end: int) -> str:
    """A record number without a label: long enough it is one; a shorter one is asked about unless the words around it
    say what it is (a time of day, a room, an amount, a measurement with its unit)."""
    value, before = text[start:end], text[max(0, start - 24):start]
    if re.search(r"\b(?:Rx ?)?BIN[ \t#:]*$", before) or re.match(r"(?:Rx ?)?BIN\b", value) or _PART_BEFORE.search(before):
        return HARMLESS                                  # the number of a payer's system, of a lot or a model: the same for many
    if before.rstrip().endswith("#") and digits(value) >= 3:
        return FOUND                                     # "Jones #4482"
    if re.fullmatch(r"(?:19|20)\d{2}", value):
        return HARMLESS                                  # a year on its own is permitted
    if re.fullmatch(r"\W*\d{0,2}\W*", value) or not digits(value) or _MONEY_BEFORE.search(before):
        return HARMLESS                                  # one or two figures name nobody
    if re.fullmatch(r"(?:\d|[1-8]\d)[ ]?[MF](?:[ ][A-Z][A-Z\d]{1,3})?|\d{1,2}w(?:ks?)?[ ]?\d?d?", value):
        return HARMLESS                                  # "70M", "71F T2DM", "38w2d"; one over 89 is an age to replace
    letters = re.sub(r"[\W\d]", "", value)
    if digits(value) <= 2 and (len(letters) + digits(value) <= 3 or all(plain(w) or w.isdigit() for w in re.findall(r"[A-Za-z]+|\d+", value))):
        return HARMLESS                                  # "A4", "Mac 3", "OR 6": too short to be anybody's
    if re.fullmatch(r"[\d.,/-]+", value) and (_COUNTED_AFTER if re.search(r"\d{5}", value) else _UNIT_AFTER).match(text, end):
        return HARMLESS                                  # "750 mL"
    if _CLOCK.fullmatch(value) and _CHECKED_BY.search(before):
        return HELD                                      # "Wristband verified by 1518": a badge
    if _CLOCK.fullmatch(value):
        near = text[max(0, start - 40):start] + " " + text[end:end + 40]
        timed = _CLOCK_BEFORE.search(before) or re.search(r"(?:\d/\d{1,4}|(?:19|20)\d{2}|(?<![\d-])(?:\d{4}-)?\d{1,2}-\d{2})[ ,]{1,4}$", before) or re.search(r"[a-z]$", value) \
            or re.search(r"(?<![\d-])" + _CLOCK.pattern + r"(?![\d-])", near) and re.search(r"[a-z][ ]+$", before)
        if not timed and re.search(r"(?:^|\n)[ \t]*$", before):      # a nursing note, each line with its time in front
            timed = len(re.findall(r"(?m)^[ \t]*(?:[01]\d|2[0-3])[0-5]\d(?=[ \t:.-])", text)) > 1
        return HARMLESS if timed else HELD               # "Dispatched 0412  On scene 0421"
    if (room := _ROOM_BEFORE.search(before)) and re.fullmatch(r"\d{1,4}[A-Za-z]?" if re.match(r"(?i)r|b", room.group()) else r"\d{1,3}", value):
        return HARMLESS                                  # "Rm 412"
    if digits(value) < 4 or value.isdigit() and len(value) < 5 or _DECIMALS.fullmatch(value) or re.fullmatch(r"\d{1,3}/\d{1,3}", value):
        return HELD
    return FOUND


_MONTH_DAY = re.compile(r"(\d{1,2})([/-])(\d{1,2})")
_DAY_MONTH_YEAR = re.compile(r"(\d{1,2})[/-](\d{1,2})[/-](?:\d{4}|\d{2})")
_WHOLES = frozenset({2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 18, 20, 24, 27, 28, 30, 56, 60})      # "4/5", "8/10", "26/30"
_MEASURE = (r"(?:strength|power|motor|mmt|grip|reflex(?:es)?|dtrs?|pulses?|pain|scores?|scored|scale|rated|rating|berg|tinetti|morse|braden|"
            r"apgars?|mmse|moca|slums|gcs|bims|cdr|vas|nprs|intensity|severity|flexion|extension|abduction|adduction|flexors?|extensors?|"
            r"dorsiflexion|plantarflexion|deltoids?|biceps|triceps|quads?|quadriceps|hamstrings?|iliopsoas|ehl|ta|gastroc|wrist|visual acuity|acuity|"
            r"vision|va|od|os|ou|ratio|bishop|index|appetite|mood|anxiety|fatigue|grade|stage)")
# The measure right before the fraction, with nothing but joining words, a side or another fraction between them.
_MEASURED_BEFORE = re.compile(
    r"(?i)\b" + _MEASURE + r"\b(?:[ \t:=,(]|\b(?:is|was|were|are|of|at|to|from|and|or|now|still|about|only|max(?:imum)?|min(?:imum)?|peak|highest|lowest|level|reported|reports|as|worst|best|rest|with|activity|movement|r|l|right|left|bilat(?:eral(?:ly)?)?|"
    r"[rlb][ul]e|ue|le|improved|worsened|decreased|increased|rated|scored|score|today|" + _MEASURE + r")\b|\d{1,2}/\d{1,2}(?:[+-](?!\d))?){0,8}$")
_SCALE = re.compile(r"(?i)\b(?:" + "|".join(SCALE_TOTALS) + r")\b(?!.*\b(?:" + "|".join(SCALE_TOTALS) + r")\b)")
_OTHER_DAY = re.compile(r"[^.\n]{0,60}?(?<![\d/])(?:0?[1-9]|1[0-2])/(?:[12]\d|3[01]|0?[1-9])(?![\d/])")
_DATED_BEFORE = re.compile(r"(?i)\b(?:on|dated?|seen|since|until|due|visit|dob|born|thru|through|adm|admit(?:ted)?|d/?c(?:'?d)?|readmit(?:ted)?|discharged?|labs?|appt|surgery|lmp|eff(?:ective)?)[ \t:]*$")


_CAUSE_AFTER = re.compile(
    r"[ \t]+(?:[A-Z]\.[ ][a-z]+|(?:[\w-]+[ ]){0,3}?[\w-]*(?:emia|itis|osis|asis|oma|opathy|ectomy|algia|penia|uria|plegia|infarct\w*|disease|syndrome|infection|injury|fracture|bleed(?:ing)?|"
    r"hemorrhage|sepsis|failure|obstruction|medications?|meds|etoh|EtOH|alcohol|dehydration|trauma|cancer|tumou?r|DM2?|HTN|CHF|COPD|UTI|PNA|PE|DVT|AKI|CKD|MI|CVA|ESRD)\b)")


_HOURS_BEFORE = re.compile(r"(?i)\b(?:(?:lab|office|clinic|visiting|front desk|pharmacy|phone|business)[ ]hours|hours of operation|open)(?:[ ](?:are|is|from))?[ ]?:?[ ]$")
# A doctor's title that a model takes for a Drive: "Dear Dr", "14:07 by Dr", "22 units written by Dr" before a name.
BY_DOCTOR = re.compile(r"(?:(?:\d{1,2}:\d{2}|\d+(?:\.\d+)?[ ]?(?:mg|mcg|units?|mL|g|tabs?)\b).{0,40}\bby|[^\d\n]{0,40}\b(?:[Dd]ear|DEAR|by|with|to|from|and|per|see|sees|saw|of|for|w/|called|told))[ ](?:Drs?|DRS?)\.?")


def date_verdict(text: str, start: int, end: int) -> str:
    """A day and a month in range that no measure stands before ("MMT 4/5", "Berg 48/56" are none)."""
    if _HOURS_BEFORE.search(text[max(0, start - 40):start]) and re.fullmatch(r"\d{1,2}[ ]?-[ ]?\d{1,2}", text[start:end]):
        return HARMLESS                                  # "Lab hours are 7-4"
    value, before = text[start:end], text[max(0, start - 60):start]
    m = _MONTH_DAY.fullmatch(value)
    if m is None:
        if years := re.fullmatch(r"(?:19|20)(\d{2})[ ]?[-–/][ ]?(19|20)?(\d{2})", value):
            # "2005-2006" and "2025-26" are years, which are permitted; "2026-03" is a month
            school = re.search(r"(?i)\b(?:school|academic|fiscal|season|fy|sy)\b[^\n]{0,16}$", before)
            return HARMLESS if years.group(2) or int(years.group(3)) > 12 or school else FOUND
        full = _DAY_MONTH_YEAR.fullmatch(value)
        if full and re.match(r"/\d", text[end:end + 2]):
            return HELD                                  # a piece of a longer run of numbers
        return FOUND
    a, sep, b = int(m.group(1)), m.group(2), int(m.group(3))
    measured = b in _WHOLES and _MEASURED_BEFORE.search(before)
    if scale := measured and _SCALE.search(measured.group()):
        score = score_of(scale.group(), a, b, text[end:end + 16])
        if score is None:
            return HELD                                  # "Epworth 6/24 9": its day or its score
        measured = score
    if _DATED_BEFORE.search(before):
        return FOUND
    if a == 0 or b == 0 and sep == "-":
        return HARMLESS                                  # "2-0", "3-0": a suture, a score
    if not (1 <= a <= 12 or 1 <= b <= 12):
        return HARMLESS                                  # "48/56": no month in it
    if measured:
        return HARMLESS
    if a > 12 or b > 31:
        return FOUND if a <= 12 and sep == "/" or a <= 31 and b <= 12 else HELD      # "3/49", a month and its year; "14/3"
    if sep == "-":
        return HELD                                      # "3-14" is a date, "7-4" hours, "10-12" a range
    if a == b == 2 and _CAUSE_AFTER.match(text, end):
        return HELD if _OTHER_DAY.match(text, end) else HARMLESS                                  # "shock 2/2 E. coli bacteremia": secondary to
    if a == b == 2 and re.search(r"[A-Za-z][ \t]*$", before) and re.match(r"[ \t]+[A-Za-z]", text[end:end + 3]):
        return FOUND if re.match(r"[ \t]+(?:at|in|on|by|for|with|and|from|w/|am|pm|then|but|or|if|when|she|he|pt)\b", text[end:end + 8]) else HELD      # "2/2 E. coli": secondary to
    return FOUND


_WARD_PART = (r"(?:\d{1,2}[ \t]*(?:north|south|east|west|center|tower|n|s|e|w)|(?:north|south|east|west)[ \t]*\d{1,2}|"
              r"(?:rm|room|bed|bay|pod|floor|level|ward)s?\.?[ \t]*#?\d{0,4}(?:-\d)?[a-z]?(?:[ \t]*(?:north|south|east|west|n|s|e|w|bed[ \t]*\d))?)")
_WARD = re.compile(r"(?i)" + _WARD_PART + r"(?:[ \t,;/]+" + _WARD_PART + r"){0,3}")


def street_verdict(text: str, start: int, end: int) -> str:
    """A model's street without a word streets have: a ward or an amount is none ("4 West", "Rm 13", "40 mg")."""
    value = text[start:end]
    if _WARD.fullmatch(value):                           # "4 West" is a ward after "to", an address after "lives at"
        plain_ward = not re.fullmatch(r"(?i)\d{1,2}[ \t]*(?:north|south|east|west)", value)
        return HARMLESS if plain_ward or re.search(r"(?i)\b(?:to|on|from|unit|floor|ward)[ \t:]+$", text[max(0, start - 10):start]) else HELD
    if re.fullmatch(r"\W*\d{0,3}[A-Za-z]?\W*", value) or generic(value) and not re.search(r"\d", value):
        return HARMLESS
    if not re.match(r"\d", value) and _all_plain(value) and not re.search(r"(?i)\b(?:unit|apt|suite|box|floor)\b", value):
        return HARMLESS                                  # "Ancef 2 g"
    if amount := re.match(r"\d{1,6}(?:\.\d+)?", value):
        if _UNIT_AFTER.match(value, amount.end()) and not re.search(r"[A-Z]", value):
            return HARMLESS                              # "40 mg written by"
    return HELD
