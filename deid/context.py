"""Is a word that is also a name a person here? The words around it decide (2026-12-09).

Names such as Will, May, Grace, Hope, Mark, Bill, Drew or Summer are ordinary words in clinical notes.
Capitals alone cannot tell them apart: a sentence starts with "Will follow up" and with "Will reports",
and a note written in capitals has none to read. The grammar around the word does:

- a person does things: "Will reports", "Grace said", "SUMMER REPORTS LESS PAIN", "Hope is a 61 yo";
- a person is spoken to and about: "spoke with Will", "told Grace to", "called Mark at home",
  "interpreter Faith", "Will's mother";
- the word is used as a word when it is followed by a base verb or a noun ("Will follow up", "Drew blood",
  "Mark tender joints", "Bill to Medicare", "Iris coloboma", "Case manager", "MAX ASSIST"), by a hyphen
  ("Faith-based") or by a colon ("Iris: round").

`person_context` and `word_use` answer for one span. A field label that names a person decides before
either is asked (contracts.tables.field_category). Nothing here derives a token from a value.
"""

from __future__ import annotations

import re

# Finite verbs a person does, as written right after a name.
PERSON_VERBS = frozenset("""
reports reported says said states stated denies denied endorses endorsed complains complained admits admitted
describes described feels felt wants wanted notes noted presents presented returns returned arrives arrived comes
came goes went calls called agrees agreed declines declined refuses refused prefers preferred requests requested
asks asked tells told thinks thought believes believed knows knew understands understood lives lived works worked
takes took uses used needs needed continues continued walks walked drives drove sleeps slept eats ate smokes smoked
drinks drank mentions mentioned expresses expressed voices voiced verbalizes verbalized confirms confirmed
reports, states, brought brings visited visits accompanied accompanies wishes wished hopes hoped worries worried
fell falls tolerated tolerates ambulates ambulated attends attended missed misses quit quits stopped stops
started starts lost loses gained gains moved moves helps helped consulted signed wrote ordered dictated""".replace(",", "").split())
# Said of a patient in a few words, after a whole name only: "May Vandermeer seen." ("Mark seen on the skin").
_PASSIVE = frozenset("""seen evaluated examined discharged counseled counselled consented scheduled rescheduled notified contacted
cleared identified intubated extubated transferred referred here agreeable aware""".split())
# "Hope is a 61 yo", "Will is doing well": a copula with a person's predicate.
_COPULA_PERSON = re.compile(r"(?i)^[ \t]+(?:is|was)[ \t]+(?:an?[ \t]+(?:[a-z-]+[ \t]+){0,3}\d{1,3}[ \t-]*"
                            r"(?:yo|y/o|y\.o\.|years?|yrs?|-year)"
                            r"|doing|feeling|seen|here|alert|awake|oriented|tolerating|ambulating|visiting|staying|"
                            r"living|working|accompanied|retired|married|divorced|widowed|pregnant)\b")
_APPOSITIVE_AGE = re.compile(r"(?i)^,[ \t]+(?:an?[ \t]+)?\d{1,3}[ \t-]*(?:yo|y/o|years?|-year)")
FUNCTION_WORDS = frozenset("""a an the and or but nor to of in on at by for with from about as into onto over under
after before during since until via per than then so if when while both all each either neither also still just only
too again now here there today tonight yesterday tomorrow later soon always never often already not who which that
whose whom himself herself themselves itself he she they we you i it him her them us me his hers their theirs our
ours my mine your yours this these those both together alone directly personally himself""".split())
# Base forms of common verbs: after a name in the middle of a sentence they make a question or a clause
# ("Will Turner need a ride?", "let Grace know"), never a noun use of the word.
BASE_VERBS = frozenset("""need want have go come see take get make call return follow start stop continue be do
know feel think say tell ask bring try give keep leave let help use work live walk drive sleep eat drink smoke pay
schedule arrange discuss review check recheck monitor repeat refer order obtain contact notify update send fax email
increase decrease hold resume add change switch consider plan expect hope wish agree decline refuse prefer require
receive undergo attend visit stay move fall attend wait remember forget understand decide recommend advise suggest proceed""".split())
_KIN = frozenset("""mother father mom dad mum wife husband spouse partner son daughter sister brother sibling
siblings family parents parent caregiver friend children kids child grandson granddaughter grandmother grandfather
aunt uncle niece nephew fiance fiancee cousin""".split())
_CONTACT_BEFORE = re.compile(
    r"(?i:\b(?:spoke|speak|speaking|talked|talk|talking|met|meet|meeting|discussed|reviewed|went[ \t]+over)[ \t]+"
    r"(?:with|to)[ \t]+(?:(?:pt|patient)(?:'s|’s)?[ \t]+)?"
    r"|\b(?:called|phoned|texted|emailed|paged|told|asked|informed|advised|notified|instructed|educated|reassured|"
    r"counsel(?:l)?ed|thanked|updated|reminded|greeted|consoled|visited|seen[ \t]+with|visited[ \t]+by|"
    r"accompanied[ \t]+by|brought[ \t]+(?:in[ \t]+)?by|driven[ \t]+(?:in[ \t]+)?by|according[ \t]+to|per|"
    r"left[ \t]+(?:a[ \t]+)?(?:voice ?mail|message)[ \t]+for|message[ \t]+for|letter[ \t]+to)[ \t]+)$")
_ROLE_BEFORE = re.compile(
    r"(?i:\b(?:interpreter|translator|chaplain|aide|sitter|roommate|room[ \t]?mate|coach|teacher|social[ \t]+worker|"
    r"case[ \t]+manager|therapist|pharmacist|driver|landlord|boss|co-?worker|pastor|priest|rabbi|imam|nurse|"
    r"caregiver|guardian|neighbou?r|friend|fianc[eé]e?|girlfriend|boyfriend|partner)s?[ \t]*,?[ \t]+)$")
_AUXILIARIES = frozenset("is was has had are were will would can could should does did might must shall".split())
_DETERMINERS = frozenset("""a an the his her their my your our its this that these those front-wheeled rolling wheeled
standard new old living""".split())
_SENTENCE_START = re.compile(r"(?:^|[.!?;:\n]|^[ \t]*[-*•]|\n[ \t]*[-*•]|\n[ \t]*\d{1,2}[.)])[ \t\"“'(]*$")
_TOKEN = re.compile(r"[^\W\d_][^\W\d_'’]*(?:['’][^\W\d_]+)?")
_WEEKDAYS_MONTHS = frozenset("""monday tuesday wednesday thursday friday saturday sunday january february march april
may june july august september october november december""".split())


_LOOK = 600                                             # characters: a file on one long line is judged piece by piece


def caps_line(text: str, position: int) -> bool:
    """The line around `position` carries no casing signal: it has letters and none is lower case (a note
    in capitals), or every word of three or more letters after its label starts with a capital (a Title
    Case heading such as "Plan: Will Recheck Labs In 3 Months")."""
    start = max(text.rfind("\n", 0, position) + 1, position - _LOOK)
    end = text.find("\n", position, position + _LOOK)
    line = text[start:end if end >= 0 else position + _LOOK]
    if any(ch.isalpha() for ch in line) and not any(ch.islower() for ch in line):
        return True
    body = line.split(":", 1)[1] if ":" in line[:position - start] else line
    words = [w for w in _TOKEN.findall(body) if len(w) >= 3]
    return len(words) >= 3 and all(w[:1].isupper() for w in words)


def _next(text: str, end: int) -> re.Match | None:
    """The word right after `end`, past a space or two; None when punctuation, a wide gap or the line's end comes first."""
    i = end
    while i < len(text) and i - end < 3 and text[i] == " ":
        i += 1
    return _TOKEN.match(text, i) if i > end else None


def sentence_start(text: str, start: int) -> bool:
    return bool(_SENTENCE_START.search(text[max(0, start - 12):start]))


def _verb(word: str) -> bool:
    return word.lower().strip("'’") in PERSON_VERBS


def _surname_like(word: str, caps: bool) -> bool:
    """A word that can be the next part of a name: written with a capital (all capitals in a capitals line),
    not a verb, a small word, a weekday or a month."""
    low = word.lower()
    if low in FUNCTION_WORDS or low in PERSON_VERBS or low in _WEEKDAYS_MONTHS:
        return False
    if caps:
        return word.isupper()
    return len(word) == 1 and word.isupper() or (word[:1].isupper() and word[1:2].islower())


def in_label(text: str, start: int) -> bool:
    """The word is part of a field label: the line goes on to a colon within 40 characters and has none
    before the word ("Miles walked per week: 10")."""
    line_start = text.rfind("\n", 0, start) + 1
    if ":" in text[line_start:start]:
        return False
    line_end = text.find("\n", start)
    line = text[start:line_end if line_end >= 0 else len(text)]
    colon = line.find(":")
    return 0 <= colon and start - line_start + colon <= 40 and not re.search(r"[.!?;]", line[:colon])


def person_after(text: str, start: int, end: int) -> int | None:
    """The end of a name when the words after it show a person: a finite verb ("Will reports"), a
    copula with a person's predicate, an age after a comma, or a possessive before a relative. A
    capitalised surname may come first ("Grace Bell said"); the returned end then includes it."""
    if in_label(text, start):
        return None
    caps = caps_line(text, start)
    rest = text[end:end + 80]
    if re.match(r"['’]s[ \t]+(\w+)", rest) and re.match(r"['’]s[ \t]+(\w+)", rest).group(1).lower() in _KIN:
        return end
    nxt = _next(text, end)
    stop = end
    if nxt is not None and _surname_like(nxt.group(0), caps) and not _verb(nxt.group(0)):
        after = _next(text, nxt.end())
        if (after is not None and (_verb(after.group(0)) or after.group(0).lower() in _PASSIVE)) or _COPULA_PERSON.match(text[nxt.end():nxt.end() + 60]):
            return nxt.end()
        stop = nxt.end()
    if nxt is not None and stop == end and _verb(nxt.group(0)) and (caps or nxt.group(0).islower()):
        return end
    if _COPULA_PERSON.match(text[end:end + 60]) or _APPOSITIVE_AGE.match(text[end:end + 30]):
        return end
    return None


def person_before(text: str, start: int, end: int) -> bool:
    """Spoken to or about, or named after a role: "spoke with Will", "told Grace to", "interpreter Faith".
    The word after the name must not be a noun that makes it a word ("Case manager", "Walker at")."""
    before = text[max(0, start - 50):start]
    if not (_CONTACT_BEFORE.search(before) or _ROLE_BEFORE.search(before)):
        return False
    nxt = _next(text, end)
    if nxt is None:
        return True
    word = nxt.group(0)
    return (word.lower() in FUNCTION_WORDS or _surname_like(word, caps_line(text, start)) or _verb(word))


def person_context(text: str, start: int, end: int) -> bool:
    return person_after(text, start, end) is not None or person_before(text, start, end)


def word_use(text: str, start: int, end: int) -> bool:
    """The word is used as an ordinary word here: followed by a hyphen and a lower-case word
    ("Faith-based"), by a colon ("Iris: round"), or by a lower-case word that is no person's verb at the
    start of a sentence ("Will follow up", "Drew blood", "Bill to Medicare") or, anywhere, by a lower-case
    noun ("Case manager", "Ward round"). In a line written in capitals any following word that is no
    person's verb counts ("MAX ASSIST", "WILL CALL"). A person's context always wins."""
    rest = text[end:end + 3]
    if re.match(r"-[a-z]", rest) or rest[:1] == ":":
        return True
    if person_context(text, start, end):
        return False
    previous = re.search(r"([^\W\d_]+)[ \t]+$", text[max(0, start - 30):start])
    if previous and previous.group(1).lower() in _DETERMINERS:
        return True                                  # "a walker", "her Will", "the Case"
    nxt = _next(text, end)
    if nxt is None:
        return False
    word = nxt.group(0)
    if word.lower() in _AUXILIARIES:
        return False                                 # "Holly is a shrub" or "Holly is a pleasant 54-year-old": asked
    if word in ("AND", "OR") and not text[start:end].isupper():
        return False                                 # "AFIB, Page AND COPD": a capital that says something
    if caps_line(text, start):
        return not _verb(word)                       # "PT WILL CALL", "MAX ASSIST", "Will Recheck Labs"
    if not word[:1].islower():
        return False
    if sentence_start(text, start):
        return not _verb(word)
    if text[start:start + 1].isupper():
        previous_name = re.search(r"([A-Z][a-z'’-]+)[ \t]+$", text[max(0, start - 30):start])
        if previous_name and previous_name.group(1).lower() not in FUNCTION_WORDS | _DETERMINERS:
            return False                             # "Will Turner need", "Grace Bell called": one name
        if word in BASE_VERBS:
            return False                             # "Will Turner need a ride?": a question, not a noun use
    return word not in FUNCTION_WORDS and not _verb(word) and word not in _KIN


# Given names that are ordinary words, for the context rule that adds a person the models missed.
GIVEN_WORD_NAMES = frozenset("""will may june april august grace hope faith joy mark bill pat sue frank rich drew chase
miles grant art gene ray dawn rose iris ivy lily holly amber summer penny jack max olive violet ruby pearl ginger
crystal daisy heather rocky don storm reed patience mercy prudence constance ernest sandy rusty dusty duke earl dean
guy rod bud skip chip buck cliff glen carol bob sage sky star river brook win angel chance hunter cole mason parker
carter tucker sawyer sterling august autumn winter misty sunny honey cherry ginger""".split())
