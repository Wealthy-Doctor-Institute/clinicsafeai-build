"""What one detection covers and whether it can be an identifier at all (2026-12-22).

A detector's raw finding is often right about the place and wrong about its edges or its type: "Dr. Shin",
"98-year-old", "Michael Vaughn, MD" as an organisation, "4 West<line break>Rm 308A" as a street, a claim number
as a telephone number. Others cannot be what they are called: "ASA III. A1c 7.4%" as a member number,
"Emergency Department" as an employer, "MMT 4/5" as a date. `refine` corrects or drops each finding
before the findings are joined (deid/pipeline.py), in detection and in the check of the shared text alike:

- edges: a title, a role and credentials stay readable (D-23); an age is its number; a finding does
  not run over a line break into the next field, nor over the end of a sentence;
- type: the label right before a number says what it is ("Claim #", "Member ID", "CPSO#");
- shape: a record number has four digits or more unless a label says so, a day and month are in range, a
  street is written as one;
- meaning: a department, a learned society, an abbreviation, an instrument or a sign named after
  somebody is no person, place or employer, unless the words before it say so ("works at ...").

A rule here takes time proportional to the finding, not to the text (SEC-10).
"""

from __future__ import annotations

import copy
import re
from bisect import bisect_right

from contracts.tables import field_label_before

from .ages import age_span, decade_of_many
from .chart_patterns import _CARE_HOME, _FACILITY, _ROAD, _UNIT, KIN, ROAD_MORE
from .context import BASE_VERBS, person_context
from .deadline import check
from .names import NAME_TYPES
from .precision import _EMPLOYER_BEFORE, WORD_NAMES, _joined, doubtful_ranges, inside, trim_name
from .proof import (BY_DOCTOR, FOUND, HARMLESS, HELD, answer, date_verdict, digits, field_name, generic, name_verdict, number_verdict, place_verdict, plain,
                    street_verdict)
from .taxonomy import COUNTRIES, COUNTRY_CODES, PAYER_NAMES, US_STATES, to_canonical
from .vocabulary import CREDENTIAL, CREDENTIAL_ALONE, ROLE_HEAD, TITLE_HEAD

_NUMBERS = frozenset({"SSN", "MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID"})
_LABELLED = _NUMBERS | {"PHONE", "FAX", "BIOMETRIC"}
_PLACES = frozenset({"ORGANIZATION", "HOSPITAL", "LOCATION", "CITY"})
_WITH_DIGITS = _LABELLED | {"DATE", "AGE", "ZIP", "IP"}

# -- the label before a number ----------------------------------------------------------------------------------
# What the words right before a number call it. A word that can stand before other things ("order", "group") is
# read as a label only when "#", "no.", "ID" or a colon follows it (`marked`).
_LABELS: list[tuple[str, str, str]] = [            # type, words that are labels alone, words that need a mark
    ("SSN", r"ssn|ss|social security|social insurance|sin", ""),
    ("MRN", r"mrn|m\.r\.n\.?|mr|med(?:ical)? rec(?:ord)?s?|chart", r"unit|hospital"),
    ("HEALTH_PLAN", r"member(?: id)?|subscriber(?: id)?|policy(?: ?holder)?|medicaid(?: id)?|medicare(?: id)?|mbi|ohip|ramq|nam|phn|hcn|"
                    r"ahc(?:ip)?(?: phn)?|health ?card|health insurance|mhsc|beneficiary(?: id)?",
     r"group|insurance|insured|plan|ins"),
    ("ACCOUNT", r"account|acct|a/c|invoice", r"billing|guarantor"),
    ("LICENSE", r"npi|dea|licen[sc]e|lic|cpso|clia|upin|driver'?s? licen[sc]e|dl", r"registration|certificate|cert|reg|billing"),
    ("DEVICE", r"serial|s/n|sn|udi|mac address", r"device|implant|pacemaker|generator|lead"),
    ("VEHICLE", r"licen[sc]e plate|plate|vin|tag", ""),
    ("ID", r"id|claim|accession|confirmation|authorization|auth|encounter|csn|requisition|rx|prescription|job|docket|passport|"
           r"study id|subject id|participant id|patient id|pt id|case (?:no|number)|tracking|prior auth(?:orization)?",
     r"case|reference|ref|order|acc|path|pa|specimen|visit|referral|ticket|file|incident|report|sample|barcode|employee|badge|band|"
     r"document|req|fin|record locator|subject|participant|control"),
    ("FAX", r"fax|facsimile", ""),
    ("PHONE", r"phone|telephone|tel|cell|mobile|pager|beeper|callback|call back|ph", r"home|work|contact"),
]
_MARK = r"(?:[ \t]*(?:\b(?:id|no|nos|num|number|nbr|card|code)\b\.?|#))"
_LABEL_BEFORE = re.compile(
    r"(?i)(?<![\w-])(?:" + "|".join(
        rf"(?P<{kind}>(?:{alone})\.?(?:{_MARK})*[ \t]*[:=.]?" + (rf"|(?:{marked})\.?(?:{_MARK}+[ \t]*[:=]?|[ \t]*[:=])" if marked else "") + ")"
        for kind, alone, marked in _LABELS) + r")[ \t]*(?:(?:is|was)[ \t]+)?[\"'(#]?$")


# "aetna id W2281 90417", "PCN MEDDPRIME, ID 673172438": the card of a health plan.
_PLAN_ID = re.compile(r"(?i)\b(?:insurance|ins|payer|plan|pcn|coverage|" + "|".join(re.escape(p) for p in sorted(PAYER_NAMES, key=len, reverse=True))
                      + r")\b[^\n;.]{0,20}\bid[ \t]*(?:#|no\.?|number)?[ \t]*:?[ \t]*$")


def labelled_type(text: str, start: int) -> str | None:
    """The type the label right before `start` gives a number ("Claim #: ", "Member ID ", "CPSO# "), or None."""
    m = _LABEL_BEFORE.search(text, max(0, start - 48), start)
    if m and m.lastgroup == "ID" and _PLAN_ID.search(text, max(0, start - 64), start):
        return "HEALTH_PLAN"
    return m.lastgroup if m else None


# -- edges --------------------------------------------------------------------------------------------------------
_EDGE = " \t\r\n,;:.\"'“”‘’[]"
_SENTENCE_BREAK = re.compile(r"(?<=\b[a-z]{3})[.!?][ \t]+(?=[A-Z])|(?<=[a-z]{4})[.!?][ \t]+(?=[A-Z])|(?<=[A-Z]{3})\.[ \t]+(?=[A-Z][a-z])")
_NAME_BREAK = re.compile(r"(?<=[a-z]{2})(?<!\bSt)(?<!\b[DMJS]r)(?<!Mrs)(?<!\bMs)(?<!Dra)(?<!Sra)(?<!Prof)[.!?][ \t]+(?=[^\W\d_a-z])")      # "Bob. Heberden"
_ROOM = re.compile(r"(?i)(?:rm|room|bed|bay|unit|floor|suite|ste)\.?[ \t]*\d{1,4}[a-z]?\b[ \t]*")
_TAIL_AFTER_COMMA = re.compile(r"[ \t]*,[ \t]*\(?" + CREDENTIAL + r"(?:[ \t,/&]+" + CREDENTIAL + r")*\)?[ \t]*,?$")
_TAIL_ALONE = re.compile(r"[ \t]+\(?" + CREDENTIAL_ALONE + r"(?:[ \t,/&]+" + CREDENTIAL + r")*\)?[ \t]*[,.]?$")
_TAIL_CUT = re.compile(r"[ \t]*,?[ \t]*[MD]\.$")                  # "Rebecca Stahl, M." before "D."
_RELATIVE_HEAD = re.compile(r"(?:" + KIN + r")[ \t]+(?=[^\W\d_a-z])")
# The time of day after a date, whole or cut ("09.01.2025 08" before ":41"). Four digits are one only after a year or a wide gap.
_TIME_AFTER = re.compile(r"(?<=\d)(?:[ \t]*,|[ \t]+(?:at|@))?[ \t]+(?:\d{1,2}:\d{2}(?::\d{2})?(?:[ \t]?[AaPp]\.?[Mm]\b\.?)?|\d{1,2}(?=$)|(?:[01]\d|2[0-3])[0-5]\d)$")
_CREDENTIAL_NAMES = re.compile(CREDENTIAL_ALONE + r"(?:[\s,/&]+" + CREDENTIAL + r")*")
_LINE_LABEL = re.compile(r"[ \t]*[\w #./]{1,24}:")


def _strip(text: str, start: int, end: int) -> tuple[int, int]:
    while start < end and text[start] in _EDGE:
        start += 1
    while end > start and text[end - 1] in _EDGE and text[end - 1] != ".":      # "Daniel C.", "Acme Inc."
        end -= 1
    return start, end


def _pieces(text: str, start: int, end: int, entity: str) -> list[tuple[int, int]]:
    """The finding cut at the line breaks and sentence ends it should not run over."""
    value = text[start:end]
    cuts: list[tuple[int, int]] = [m.span() for m in re.finditer(r"[ ]*\t[ \t]*|[ ]*\|[ ]*|(?<!\d)[ ]+/[ ]+(?!\d)|[ ]{3,}", value)]      # cells, "Isenberg / Chu"
    if "\n" in value:
        if entity in NAME_TYPES:
            cuts += [m.span() for m in re.finditer(r"[ \t]*\n[ \t\n]*", value) if not _wrapped_name(text, start, start + m.start(), start + m.end(), end)]
        elif entity in _WITH_DIGITS:
            first = value.split("\n", 1)[0]
            whole = (entity in ("PHONE", "FAX") and digits(first) < 7 and "\n\n" not in value) or (
                entity == "DATE" and not digits(first) and "\n\n" not in value)
            cuts += [] if whole else [m.span() for m in re.finditer(r"[ \t]*\n[ \t\n]*", value)]
        else:
            for m in re.finditer(r"[ \t]*\n[ \t\n]*", value):
                if entity == "STREET":
                    cuts.append(m.span())
                    continue
                rest = text[start + m.end():start + m.end() + 40]
                if (m.group().count("\n") > 1 or rest[:1].isdigit() or _LINE_LABEL.match(rest)
                        or generic(value[:m.start()]) or generic(value[m.end():])):
                    cuts.append(m.span())
    if entity in _PLACES or entity == "STREET":
        cuts += [m.span() for m in _SENTENCE_BREAK.finditer(value)]
    elif entity in NAME_TYPES:
        cuts += [m.span() for m in _NAME_BREAK.finditer(value)]
    if not cuts:
        return [(start, end)]
    out, at = [], 0
    for a, b in sorted(cuts):
        if a > at:
            out.append((start + at, start + a))
        at = max(at, b)
    out.append((start + at, end))
    return [p for p in (_strip(text, *p) for p in out) if p[1] > p[0]]


def _wrapped_name(text: str, start: int, a: int, b: int, end: int) -> bool:
    """A name that running text broke over a line end ("... , Kealani<line break>Kahananui has"): other words come
    before it on its line, and one side of the break is a single word; or the line ends with a hyphen."""
    if text.count("\n", a, b) != 1 or _LINE_LABEL.match(text[b:b + 30]):
        return False
    if text[a - 1:a] == "-":
        return True
    line = text.rfind("\n", 0, a) + 1
    if not text[line:start].strip() or "\t" in text[line:start] or "|" in text[line:start]:
        return False                                     # a line of its own: a list, an address, a signature; or a cell
    return len(text[start:a].split()) == 1 or (len(text[b:end].split()) == 1 and a - line >= 40)


_FIGURE = re.compile(r"[ \t,;-]+[#(]?[A-Z]{0,3}\d[\d.,/%-]*(?![^\W\d_])")


def _without_time(text: str, start: int, end: int) -> int:
    """Where a date ends when the time of day after it is left out: a time names nobody and the reader needs it."""
    m = _TIME_AFTER.search(text[start:end])
    if m is None or not m.start():
        return end
    date, time = text[start:start + m.start()], m.group().strip(" \t,@at")
    whole = re.search(r"(?:19|20)\d{2}|\d[/.-]\d{1,2}[/.-]\d{2}$", date)
    if len(time) <= 2:
        cut = bool(whole) and re.match(r":\d{2}", text[end:end + 3])
    else:
        cut = ":" in time or whole or "  " in m.group() and re.search(r"\d[/.-]\d|[A-Za-z]{3}\.?[ ]\d", date)
    return start + m.start() if cut else end


def _cut_name(text: str, start: int, end: int) -> tuple[int, int, list[tuple[int, int]]]:
    """A name without the title or role before it, and without the credentials or figures after it; and the pieces
    cut off that may be names of their own."""
    rest: list[tuple[int, int]] = []

    def leave(a: int, b: int) -> None:
        a, b = _strip(text, a, b)
        if b > a and re.search(r"[^\W\d_a-z]", text[a:b]) and not _known_words(text[a:b]):
            rest.append((a, b))

    while m := (TITLE_HEAD.match(text, start, end) or ROLE_HEAD.match(text, start, end)):
        if m.end() >= end or not text[m.end()].isalpha() or not (text[m.end()].isupper() or m.re is TITLE_HEAD):
            break
        start = m.end()
    if relative := _RELATIVE_HEAD.match(text, start, end):
        start = relative.end()                           # "grandma Kevin"
    inner = [m for m in _INNER_TITLE.finditer(text, start + 1, end) if re.search(r"\b[a-z]{2,}\b", text[start:m.start()])]
    if inner and text[inner[-1].end():inner[-1].end() + 1].isupper():
        leave(start, inner[-1].start())
        start = inner[-1].end()                          # "Report to RN Stephanie"
    if figure := _FIGURE.search(text, start, end):
        leave(figure.end(), end)
        end = figure.start()                             # "Ancef 2", "Lee 45"
    if (colon := text.rfind(":", start, end)) >= 0:
        label = text[start:colon]
        if not field_label_before(label + ": ") and not ROLE_HEAD.match(label + ": x"):
            leave(start, colon)
        start = colon + 1                                # "MI: S", "Interpreter: Rosa"
        start, end = _strip(text, start, end)
        if end - start < 2:
            return start, start, rest
    value = text[start:end]
    tail = _TAIL_AFTER_COMMA.search(value) or _TAIL_ALONE.search(value)
    if tail and tail.start() > 0:
        end = start + tail.start()
    elif (cut := _TAIL_CUT.search(value)) and cut.start() > 0 and re.match(r"[ ]?[DO]\.", text[end:end + 3]):
        end = start + cut.start()
    if glued := re.search(r"(?<=[a-z])(?:DOB|MRN|SSN|Sex|Age|Phone)$", text[start:end]):
        end = start + glued.start()                      # "MariaGonzalezDOB"
    start, end = _strip(text, start, end)
    while (last := _LAST_WORD.search(text, start, end)) and _no_surname(last.group(1), text[end:end + 14]):
        end = last.start()                               # "Eastman Jun" before "20, 2024", "Lee Clinic"
    return start, end, rest


_INNER_TITLE = re.compile(r"\b(?:RN|LPN|NP|MD|Drs?|Mrs?|Ms|Miss)\b\.?[ ]")
_LAST_WORD = re.compile(r"[ \t,]+([^\W\d_]+)\.?$")
_CALENDAR = frozenset("""jan feb mar apr jun jul aug sep sept oct nov dec january february march july september october november december
mon tue tues wed thu thur thurs fri sat sun monday tuesday wednesday thursday friday saturday sunday""".split())


# Words that follow a name in a line and are nobody's surname. The list stays short on purpose: a surname that
# is cut off is left visible ("Jose Ward", "Anna Post").
_AFTER_A_NAME = frozenset("""clinic hospital department center centre office visit note notes report patient provider medical records pharmacy
laboratory unit room date phone fax address email signed electronically consult consultation appointment exam history assessment workstation
specialty procedure dea npi mrn dob ssn ext""".split())


# The rest of a date after its month or weekday: a day with a year, a weekday's date, or a day that ends the phrase.
_DATE_AFTER = re.compile(r"\.?,?[ ]{1,2}(?:(?:0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?(?:,?[ ]{1,2}(?:19|20)\d{2}\b|(?=[ \t]*(?:$|[.;\n)|]))|(?:st|nd|rd|th)\b)|(?:19|20)\d{2}\b|\d{1,2}[/.-]\d{1,2})")


def _no_surname(word: str, after: str) -> bool:
    """A month or a weekday is one only before the rest of a date: "Lee Jun", "Li Sun 12 Rm" and "Anna March, 54" are names."""
    low = word.lower()
    return low in _AFTER_A_NAME or low in _CALENDAR and _DATE_AFTER.match(after) is not None


def _known_words(value: str) -> bool:
    """Nothing but words of a clinical vocabulary, small words and figures."""
    return all(plain(w) or len(w) == 1 for w in re.findall(r"[^\W_]+(?:[-'’&/][^\W_]+)*", value))


_STREET_WORD = re.compile(
    r"(?i)\b(?:street|st|avenue|ave|av|road|rd|boulevard|blvd|drive|dr|lane|ln|court|ct|way|place|pl|terrace|ter|parkway|pkwy|circle|cir|"
    r"highway|hwy|trail|trl|square|sq|route|rte|loop|run|path|pike|plaza|alley|box|county road|crescent|cres|broadway|suite|ste|apt|"
    r"apartment|building|bldg|chemin|rue|calle|crossing|row|walk|close|bend|ridge|hill|hollow|point|turnpike|expressway|freeway)\b\.?")
_AGE_SEX_AFTER = re.compile(r"[ \t]*,?[ \t-]*\d{1,3}[ \t-]*(?:yo\b|y/?o\b|y\.o\.|[MF]\b|yr|year)")


def _past_label(text: str, start: int, end: int) -> int:
    """Where the number starts in a finding that took its label with it ("CPSO# 25777", "Lic. # SW67377")."""
    if glued := re.match(r"(?i)(?:mrn|ssn|acct|dob|tel|fax|ph)(?=\d)", text[start:end]):
        return start + glued.end()                       # "mrn7731904"
    if first := re.search(r"[^\s:#]*\d", text[start:end]):
        at = start + first.start()
        if at > start and labelled_type(text[start:at], at - start):
            return at
    return start


def _number_form(text: str, start: int, end: int, labelled: bool) -> tuple[int, int, str] | None:
    """The part of a record-number finding that is the number, and its verdict (deid/proof.py); None for a rest
    without figures or a single sign."""
    value = text[start:end]
    if re.search(r"\s", value) and re.search(r"[a-z]|[A-Za-z]\.[ \t]|%|\d[/]\d", value):
        tokens = [m for m in re.finditer(r"[^\s,;()]+", value) if digits(m.group()) >= 4 and not re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", m.group())]
        if tokens:
            start, end = _strip(text, start + tokens[0].start(), start + tokens[-1].end())
            value = text[start:end]
            labelled = labelled or labelled_type(text, start) is not None
        elif re.search(r"\b[a-z]{3,}", value) or re.match(r"[A-Z][a-z]+[ ]", value):
            # "ID: Zosyn D4/14, Vanc trough 17.2", "seropositive RA. DAS28 3.1": words, and no number that is anybody's
            return start, end, HARMLESS if _known_words(re.sub(r"\S*\d\S*", " ", value)) or number_verdict(text, start, end) == HARMLESS else HELD
    if labelled:
        return (start, end, FOUND) if sum(ch.isalnum() for ch in value) >= 2 else None
    return start, end, number_verdict(text, start, end)


_FACILITY_NAME = re.compile(r"[ ](?:" + _FACILITY + "|" + _CARE_HOME + r"|Associates|Hospital|Pharmacy|Laboratory|Laboratories)$")
_CLINICIAN = re.compile(r"[^\W\d_a-z][\w'’-]+(?:[ ][^\W\d_a-z][\w'’-]*)?,?[ ](?:RN|LPN|LVN|CNA|NP|CNM|CRNA|RPh|PharmD|PA-C)$|(?:RN|LPN|LVN|CNA|NP|CNM|CRNA|RPh|MD|Drs?\.?|Mr\.?|Mrs\.?|Ms\.?)[ ][^\W\d_a-z][\w'’-]*(?:[ ][^\W\d_a-z][\w'’-]*)?$")
# "Ama Iwu RDCS": letters no state shares, after two words that name no place.
_WITH_CREDENTIAL = re.compile(r"[^\W\d_a-z][\w'’-]+(?:[ ][^\W\d_a-z][\w'’.-]*){1,2},?[ ](?!MD\b)" + CREDENTIAL_ALONE + "$")
_RETIRED_FROM = re.compile(r"(?i)\b(?:retired|laid off|fired|resigned|on leave)[ ]from[ ](?:the[ ])?$")
_HOSPITAL_ONLY = re.compile(r"\b(?:Shriners|Children['’]s|Memorial|Samaritan|Sacred Heart|Presbyterian|Methodist|Deaconess)\b(?!.*(?:Church|School))")
_WEEKDAY = re.compile(r"(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day")             # "PT (Monday)"
_DR_BEFORE = re.compile(r"\bDr\.?[ ]$")
_RECORDS_OF = re.compile(r"(?<=\w)[ ](?:Medical Records|Health Records|Records Department|Release of Information)$")
_HOUSE_BEFORE = re.compile(r"(?<![\w.])\d{1,6}[A-Z]?[ ](?:[^\W\d_][\w'’.-]*[ ]){1,4}$|(?<![\w.])\d{1,6}[A-Z]?[ ]$")
_ROAD_LEFT = re.compile(r"(?:.*\w[ ])?(?:" + _ROAD + "|" + ROAD_MORE + r")\b\.?[ ]+(?=[^\W\d_a-z])")
_ROAD_THEN_TOWN = re.compile(r"(?P<road>.*\b(?:" + _ROAD + r")\b\.?" + _UNIT + r")[ \t,]+(?P<town>[^\W\d_a-z][^\d,]*?)(?:,?[ ](?P<state>[A-Z]{2})(?:[ ](?P<zip>\d{5}(?:-\d{4})?))?)?$")


# -- one finding --------------------------------------------------------------------------------------------------------
def _forms(text: str, start: int, end: int, entity: str, rules: bool, score: float = 0.0) -> list[tuple[int, int, str, str]]:
    """(start, end, type, verdict) of what is left of one finding. What a cut leaves over and may be a name of its
    own is asked about."""
    out: list[tuple[int, int, str, str]] = []
    pieces = _pieces(text, start, end, entity)
    for a, b in pieces:
        kind, verdict = entity, FOUND
        if (kind in NAME_TYPES or kind in _PLACES or kind == "STATE") and answer(text, a, b):
            continue
        if kind == "STATE" and text[a:b].casefold().strip(". ") not in US_STATES | COUNTRIES | COUNTRY_CODES:
            kind = "LOCATION"                           # a town or a scale; a country is kept, as a state is
        if len(pieces) > 1 and not re.search(r"\d" if kind in _WITH_DIGITS else r"[^\W_a-z]", text[a:b]):
            if kind in _WITH_DIGITS or _known_words(text[a:b]):
                continue                                # what a cut leaves over: "meds", "daily"
            verdict = HELD
        if kind == "CITY" and (small := re.match(r"(?:From|In|At|Near|To)[ ](?=[^\W\d_a-z])", text[a:b])) and text[a + small.end():b].lower() not in WORD_NAMES:
            a += small.end()                            # "From Mobile, AL"
        if kind in _PLACES or kind == "STREET":
            tail = _TAIL_AFTER_COMMA.search(text[a:b])
            if tail and tail.start() > 0 and not re.search(r"\d", text[a:b]) and kind != "STREET":
                kind = "DOCTOR"                         # "Michael Vaughn, MD" is a clinician, no employer
            elif kind != "STREET" and (_CLINICIAN.match(text, a, b) or _WITH_CREDENTIAL.match(text, a, b) and not _CARE.search(text[a:b])):
                kind = "DOCTOR"                         # "RN Ruta", "Dr Adeyemi"
            elif (after := re.search(r"[ ](?:of|at|from|with)[ ](?=[^\W\d_a-z])", text[a:b])) and _DR_BEFORE.search(text[max(0, a - 5):a]):
                out.append((a, a + after.start(), "DOCTOR", FOUND))
                a += after.end()                        # "Dr. Subramaniam of Blue Mesa Family Practice"
            elif records := _RECORDS_OF.search(text[a:b]):
                b = a + records.start()                 # "MGH Medical Records"
        if kind == "CITY" and _HOUSE_BEFORE.search(text[max(0, a - 48):a]) and (road := _ROAD_LEFT.match(text, a, b)):
            a = road.end()                              # "Douglass Blvd Kenai" after "2804 Frederick": the road is the street's
        if kind in NAME_TYPES and _FACILITY_NAME.search(text[a:b]):
            place = re.search(r",[ ]|[ ](?:of|at|from|with)[ ](?=[^\W\d_a-z])", text[a:b])
            if place and place.start():                 # "Stacey Todd, Avila Pharmacy", "Subramaniam of Blue Mesa Family Practice"
                out.append((*_strip(text, a + place.end(), b), "HOSPITAL", FOUND))
                b = a + place.start()
            else:
                kind = "HOSPITAL"                       # "Davis Rheumatology Associates" is no clinician
        elif kind in NAME_TYPES and " " in text[a:b] and _RETIRED_FROM.search(text[max(0, a - 40):a]):
            kind = "ORGANIZATION"
        elif kind in NAME_TYPES and _HOSPITAL_ONLY.search(text[a:b]):
            kind = "HOSPITAL"
        if kind == "ZIP" and not rules and not digits(text[a:b]):
            kind = "LOCATION"                           # "RN", "Elko": letters are no ZIP code
        if kind in NAME_TYPES:
            a, b, rest = _cut_name(text, a, b)
            out += [(c, d, kind, HELD) for c, d in rest]
            if b <= a or _WEEKDAY.fullmatch(text, a, b):
                continue
            if not rules:
                verdict = name_verdict(text, a, b) or verdict
            elif " " in text[a:b] and generic(text[a:b]):
                continue
        elif kind == "AGE":
            said = age_span(text, a, b)
            if said is None or score < 0.3 and decade_of_many(text, *said):
                continue                                # a weak guess on "in the nineties"
            a, b = said
        elif kind == "DATE":
            if not rules and (first := _DATE_BEGINS.search(text, a, b)):
                lead = _strip(text, a, first.start())
                if lead[1] > lead[0] and re.search(r"[^\W\d_a-z]", text[slice(*lead)]) and not _known_words(text[slice(*lead)]):
                    out.append((*lead, "LOCATION", HELD))      # "El Centro Sep 17"
                a = first.start()                       # "early June"
            if not rules and text[a:b].lower() in _MONTH_NAMES and person_context(text, a, b):
                out.append((a, b, "PERSON", FOUND))     # "Told May to bring the list"
                continue
            b = _without_time(text, a, b)
            verdict = date_verdict(text, a, b)
        elif kind == "STREET" and not rules:
            a, b, kind, verdict = _street(text, a, b)
            both = _ROAD_THEN_TOWN.match(text[a:b]) if kind == "STREET" else None
            if both and (both.group("state") or re.match(r"[ \t,]+(?:[A-Z]{2}\b|\d{5})", text[b:b + 8])):
                out.append((a + both.start("town"), a + both.end("town"), "CITY", FOUND))      # "2058 Tamarack Blvd Las Cruces NM"
                if both.group("zip"):
                    out.append((a + both.start("zip"), a + both.end("zip"), "ZIP", FOUND))
                b = a + both.end("road")
        elif kind in _PLACES and not rules:
            verdict = place_verdict(text, a, b, kind) or verdict
            head = trim_name(text, a, b, place=True)
            if verdict != HARMLESS and head != (a, b) and not re.search(r"[^\W\d_a-z]", text[head[1]:b]):
                verdict = place_verdict(text, *head, kind) or verdict      # "RR 16 on", "Emergency Department staff"
            kind = _place_type(text, a, b, kind)
        elif kind == "USERNAME" and not rules:
            if field_name(text[a:b]) and not _USER_BEFORE.search(text[max(0, a - 40):a]):
                verdict = HARMLESS
            elif _MISREAD.fullmatch(text[a:b]) and not _USER_BEFORE.search(text[max(0, a - 40):a]):
                word = text[a:b].replace("0", "o").replace("1", "l")
                verdict = HARMLESS if word in BASE_VERBS or plain(word) else HELD      # "rec0mmend"; "jsm1th"
        elif kind == "ZIP" and not rules and not _POSTAL.fullmatch(text[a:b]):
            a, b, verdict = _number_form(text, a, b, False) or (a, a, FOUND)
            kind = labelled_type(text, a) or "ID"
        elif kind in _LABELLED:
            if kind in ("PHONE", "FAX"):
                if date := _DATE_AND_TIME.match(text[a:b]):
                    out.append((a, a + date.end(1), "DATE", FOUND))
                    continue
                if label := _GLUED_LABEL.search(text[a:b]):
                    b = a + label.start()               # "217-555-0111Fax"
            a = _past_label(text, a, b)
            named = labelled_type(text, a)
            if named is not None and kind != "BIOMETRIC" and (named not in ("PHONE", "FAX") or digits(text[a:b]) >= 7):
                kind = named
            if kind in ("PHONE", "FAX") and digits(text[a:b]) < 7:
                kind = "ID"                             # "pager 4417", "x4417": no telephone number is so short
                named = named or (kind if _EXTENSION.match(text, a, b) else None)
            if glued := re.search(r"(?i)(?<=\d)(?:dob|ssn|acct|tel|ph)(?=\d)", text[a:b]):
                b = a + glued.start()                   # "mrn7731904dob01/02/1950"
            if kind in _NUMBERS:
                known = rules and score >= 0.8          # a rule read its label
                one = known and kind == "MRN" and b - a == 1 and text[a].isdigit()      # "MRN: 7"
                span = (a, b, FOUND) if one else _number_form(text, a, b, named is not None or known)
                if span is None:
                    continue
                a, b, verdict = span
        if b > a and verdict != HARMLESS:
            out.append((a, b, kind, verdict))
    return out


_EXTENSION = re.compile(r"(?i)(?:ext(?:ension)?|x)\.?[ ]?#?[ ]?\d{2,6}")
_DATE_AND_TIME = re.compile(r"(\d{1,2}([./-])\d{1,2}\2(?:19|20)\d{2})[ \t]+\d{1,4}$")                   # no telephone number
_GLUED_LABEL = re.compile(r"(?i)(?<=\d)(?:fax|tel|phone|cell|e-?mail|mobile|pager)\W*$")
_MONTH_NAMES = frozenset({"april", "may", "june", "august"})
_DATE_BEGINS = re.compile(r"(?i)\d|\b(?:the[ ]\d|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|mon|tue|wed|thu|fri|sat|sun)[a-z]*\b|"
                          r"f[ée]v|avr|mai|juin|ao[uû]t|d[ée]c|ene|abr|ago|dic|m[äa]r|okt|dez|genn|magg|giu|lugl|sett|ott|twent|thirt|first|second|third|"
                          r"fourth|fifth|sixth|seventh|eighth|ninth|tenth|eleventh|twelfth|christmas|easter|thanksgiving|new year)")
_POSTAL = re.compile(r"\d{5}(?:-\d{4})?|[A-Z]\d[A-Z][ -]?\d[A-Z]\d|[A-Z]{1,2}\d[A-Z\d]?[ ]\d[A-Z]{2}|\d{4,6}(?=[ ][A-Z][a-z])")
_MISREAD = re.compile(r"[a-z]+[01][a-z]+")                       # "rec0mmend": text recognition, no login
_USER_BEFORE = re.compile(r"(?i)(?:user|login|log in|handle|account|portal|mychart|id|@)[^\n]{0,24}$")
_CARE = re.compile(r"(?i)\b(?:hospitals?|medical|clinics?|health|healthcare|infirmary|pediatrics|surgery|physicians|cancer|nursing|rehab\w*|hospice|"
                   r"care|ed|er)\b")


_HOSPITAL_WORD = re.compile(r"\b(?:Samaritan|Mercy|Sacred Heart|Children['’]s|Memorial|Regional|Methodist|Presbyterian|Kaiser|Sinai|Cedars|Shriners|Deaconess|"
                            r"(?:Luke|Mary|Joseph|Vincent|Francis|Jude|Anthony|Elizabeth)['’]s)\b(?!.*(?:Church|School|Parish|Elementary|Cemetery))")


def _place_type(text: str, start: int, end: int, kind: str) -> str:
    """A hospital by its name, an employer by the words before it ("her boss at Harlan Tool & Die")."""
    value = text[start:end]
    if re.match(r"\d{3,6}[A-Za-z]?[ ]+[A-Z]", value) and not _CARE.search(value) or re.match(r"\d{1,6}[ ]", value) and _STREET_WORD.search(value):
        return "STREET"                                  # "028 Jimenez Fords", "462 E Main St"
    if kind != "HOSPITAL" and re.match(r"[ \t]+(?:ED|ER|ICU|PACU|NICU)\b", text[end:end + 6]):
        return "HOSPITAL"
    if kind in ("HOSPITAL", "CITY") and not _CARE.search(value) and _EMPLOYER_BEFORE.search(text[max(0, start - 60):start]):
        return "ORGANIZATION"
    if kind in ("ORGANIZATION", "LOCATION", "CITY") and (re.search(r"\b(?:Hospital|Medical Cent(?:er|re)|Clinic)$", value) or
                                                         _HOSPITAL_WORD.search(value) and not re.match(r",?[ ][A-Z]{2}\b", text[end:end + 5])):
        return "HOSPITAL"
    return kind


def _street(text: str, start: int, end: int) -> tuple[int, int, str, str]:
    """A model's street as one, with its verdict: a room and the patient in it ("308A Deshpande 67F") is the
    patient, and one without a street word needs a number and a capitalised word."""
    value = text[start:end]
    room = _ROOM.match(value)
    if (room or re.match(r"\d{1,4}[A-Z]?[ \t]+", value)) and not _STREET_WORD.search(value):
        lead = room.end() if room else re.match(r"\d{1,4}[A-Z]?[ \t]+", value).end()
        name = re.match(r"[^\W\d_][\w'’-]+(?:,?[ \t]+[^\W\d_][\w'’.-]*)?(?=[ \t]*,?[ \t-]*\d{1,3}[ \t-]*(?:yo\b|y/?o\b|y\.o\.|[MF]\b|yr|year|$))",
                        text[start + lead:end + 12])
        if name and name.group()[:1].isupper():
            return start + lead, start + lead + name.end(), "PERSON", FOUND
    if BY_DOCTOR.fullmatch(value) and re.match(r"\.?[ ]*[A-Z\[<*]", text[end:end + 4]):
        return start, end, "STREET", HARMLESS            # "Dear Dr. Marsh": no Drive
    if timed := re.match(r"\d{4}(?=[ ][a-z])", value):
        if number_verdict(text, start, start + timed.end()) == HARMLESS:
            return start, end, "STREET", HARMLESS        # "signed out at 0700 pending CT"
    if _STREET_WORD.search(value) and re.search(r"\d|[A-Za-z][\w'’.-]*[ \t]+[A-Za-z]", value) and not generic(value):
        return start, end, "STREET", FOUND
    if re.match(r"\d{1,6}[A-Za-z]?[ \t]+[NSEW]?\.?[ \t]*[A-Z0-9]", value) and re.search(r"[A-Za-z]{3}", value) and street_verdict(text, start, end) != HARMLESS:
        return start, end, "STREET", FOUND
    # no number and no street word: a place all the same ("lives at Heritage Oaks")
    if re.match(r"[A-Z][a-z]+", value) and not re.search(r"\d", value):
        return start, end, "LOCATION", place_verdict(text, start, end)
    return start, end, "STREET", street_verdict(text, start, end)


def inside_any(ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    """Whether one of the ranges reaches into [start, end)."""
    merged, ends = _joined(ranges)
    at = bisect_right(ends, start)
    return at < len(merged) and merged[at][0] < end


def _clinical_verdict(text: str, start: int, end: int, kind: str, proven: list[tuple[int, int]], doubtful: list[tuple[int, int]]) -> str:
    """A name or a place that lies in clinical text but for words of a clinical vocabulary ("Stage IIIC", "R IJ
    Cordis") is none; one in a doubtful range is asked about; "Maria Romberg" is a name."""
    if kind in _NUMBERS and " " in text[start:end]:
        rest = [(start + m.start(), start + m.end()) for m in re.finditer(r"\S+", text[start:end])]
        rest = [w for w in rest if not inside(proven, w[0], w[0] + len(text[slice(*w)].rstrip(".,;:)")))]
        return HARMLESS if not digits(" ".join(w for a, b in rest if (w := text[a:b]).strip(".,;:)").isdigit() or not plain(w.strip(".,;:)")))) and all(_known_words(text[a:b]) for a, b in rest) else FOUND      # "RA. DAS28 3.1"
    if kind not in _PLACES and kind not in NAME_TYPES:
        return FOUND
    words = [(start + m.start(), start + m.end()) for m in re.finditer(r"[^\W_]+(?:[-'’&/][^\W_]+)*", text[start:end])]
    free = [w for w in words if not inside(proven, *w)]
    if len(free) < len(words) and all(text[a:b].islower() for a, b in free) and re.search(r"[A-Z]", text[start:end]):
        return HARMLESS                                  # "Stage IIIC ovarian": every capital in it is proven
    if len(free) == len(words) and not inside_any(doubtful, start, end):
        return FOUND
    if len(free) < len(words) and all(plain(text[a:b]) or b - a == 1 for a, b in free):
        return HARMLESS
    free = [w for w in free if not inside(doubtful, *w)]
    return HELD if len(free) < len(words) and all(plain(text[a:b]) or b - a == 1 for a, b in free) else FOUND


def is_held(result) -> bool:
    """The finding is to be asked about, whatever the detector's score."""
    return bool((getattr(result, "recognition_metadata", None) or {}).get("held"))


def refine(text: str, results: list, clinical: list[tuple[int, int]] = ()) -> list:
    """
    The findings of every detector with their edges, types and shapes put right, and without those the text
    proves harmless (deid/proof.py). What is only doubtful is marked (`is_held`).

    Args:
        text (str): The text the findings refer to.
        results (list): Findings as Presidio's `RecognizerResult`.
        clinical (list[tuple[int, int]]): Ranges of clinical text (`deid.precision.clinical_ranges`).

    Returns:
        list: The findings, corrected ones as copies.
    """
    out, doubtful = [], None
    for r in results:
        check()
        entity = to_canonical(r.entity_type)
        if entity is None or r.entity_type == "DETECTOR_ERROR":
            out.append(r)
            continue
        rules = (r.recognition_metadata or {}).get("engine", "rules") == "rules"
        start, end = _strip(text, max(0, r.start), min(len(text), r.end))
        if end <= start:
            continue
        for a, b, kind, verdict in _forms(text, start, end, entity, rules, r.score):
            if not rules:
                if doubtful is None:
                    doubtful = doubtful_ranges(text)
                told = _clinical_verdict(text, a, b, kind, clinical, doubtful)
                if told == HARMLESS:
                    continue
                verdict = verdict or told
            if (a, b, kind) == (r.start, r.end, r.entity_type) and verdict == FOUND:
                out.append(r)
                continue
            fixed = copy.copy(r)
            fixed.start, fixed.end, fixed.entity_type = a, b, kind
            if verdict == HELD:
                fixed.recognition_metadata = {**(r.recognition_metadata or {}), "held": True}
            out.append(fixed)
    return out
