"""Who a name in a text can be, read from what stands around it (F-07, F-14, R7.2).

A name linker that only compares spellings gives a husband "Chris" the code of his wife "Christine Lee", and Restore
names then writes her name for his. The text says who is meant: a family word, a patient label, a title or a record
number beside the name. This module reads that for every name of a file; `deid.names.NameIndex` decides with it.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from contracts.tables import NOT_NAME_VALUES

from .eponyms import EPONYM_NOUNS, EPONYMS, MORE_EPONYMS
from .names import COMMON_WORDS, LABELLED, RELATIVE, Named, NameIndex, alias_context, name_key
from .word_senses import another_meaning, said_of_a_person

# Family and company words: a person named after one is not the patient. "the child Ana" can be, "her child Ana" cannot.
_KIN = (r"(?:(?:ex-|late )?(?:wife|husband)|spouse|partner|fianc[eé]e?|girlfriend|boyfriend|hubby|"
        r"(?:step|grand|god|foster |half[- ])?(?:mother|father|mom|mum|dad|daughter|son|sister|brother|parent)(?:-in-law)?|"
        r"grand(?:child|ma|pa)|(?<=her )child|(?<=his )child|(?<=their )child|cousin|niece|nephew|aunt|uncle|sibling|"
        r"caregiver|carer|guardian|friend|neighbou?r|lodger|roommate|housemate|landlord|landlady|emergency contact|next of kin|"
        r"hij[oa]|espos[oa]|marido|mujer|madre|padre|herman[oa]|abuel[oa]|ti[oa]|sobrin[oa]|prim[oa]|"
        r"fils|fille|mari|femme|[ée]pou(?:x|se)|m[èe]re|p[èe]re|fr[èe]re|s[oœ]ur|"
        r"sohn|tochter|ehemann|ehefrau|mutter|vater|bruder|schwester|figli[oa]|marito|moglie|fratello|sorella)")
_KIN_MANY = (r"(?:(?:step|grand)?(?:sons|daughters|children|mothers|fathers|parents)|kids|brothers|sisters|siblings|nieces|nephews|"
             r"friends|cousins|aunts|uncles|roommates|neighbou?rs)")
_TITLE = r"(?:(?:mr|mrs|ms|miss|mx|dr)\.?[ \t]+)?"
_NAME = r"(?-i:[A-Z][\w'’-]*(?:[ ][A-Z][\w'’-]*)?)"
_WHOSE = r"(?:her|his|their|my|(?:patient|pt)['’]?s)"
_KIN_BEFORE = re.compile(
    rf"(?i)(?<![\w-])(?:(?P<one>{_KIN})(?:(?:['’]s)?[ \t]+name(?:[ \t]+is)?|[ \t]+(?:is|was|named|called))?[ \t]*[,:(–-]?[ \t]*"
    rf"|{_WHOSE}[ \t]+(?P<wrapped>{_KIN})\n"                                                 # "her husband", and the name on the next line
    rf"|(?P<patients>{_KIN})[ \t]+(?:of|to)[ \t]+(?:(?:the|this)[ \t]+)?(?:patient|pt)[ \t]*[,:(–-][ \t]*"
    rf"|(?P<many>{_KIN_MANY})[ \t]*[,:(]?[ \t]*(?:are[ \t]+|named[ \t]+)?(?:{_NAME}(?:,[ \t]*(?:and[ \t]+)?|[ \t]+(?:and|&)[ \t]+)){{0,5}}"
    rf"|(?P<company>accompanied by|lives with|married to|brought (?:in )?by|driven (?:in )?by)[ \t]+(?:her[ \t]+|his[ \t]+)?"
    rf"){_TITLE}[\"“'‘(]?(?-i:(?:[A-Z]\.[ ]?)*)$")
_KIN_OF = re.compile(rf"(?i)(?<![\w-])(?:{_KIN}|{_KIN_MANY})[ \t]+of[ \t]+{_TITLE}$")                     # "wife of Chris"
# "Chris, her husband, called" and "Chris (husband)"; not "Christine, her husband Paul and son", "Christine (mother of two)".
_NOT_KIN = r"(?![ \t]*,?[ \t]*(?:and|or|of|&)\b)(?![ \t]*[,:(]?[ \t]*(?-i:[A-Z]))"
_KIN_AFTER = re.compile(
    rf"(?i)[\"”']?[ \t]*(?:(?:[,(–-]|is\b|was\b)[ \t]*(?:the[ \t]+)?{_WHOSE}[ \t]+|\([ \t]*|,[ \t]*(?={_KIN}[ \t]*[,.;:)\n]))(?P<kin>{_KIN})\b{_NOT_KIN}")
_LABEL_BEFORE = re.compile(
    rf"(?i)(?:(?<![\w'’-])(?:patient|pt|paciente|patiente?|patientin|paziente|nombre|nom|nome)(?:[ \t]+name)?\.?[ \t]*[:#(–-]?"
    rf"|(?:^|[\n|;\t]|  )[ \t]*(?:(?:full )?name|re|regarding|client|resident|member)[ \t]*:)[ \t]*{_TITLE}$")
_TITLE_BEFORE = re.compile(r"(?i)(?<![\w'’-])(?:mr|mrs|ms|miss|mx|dr|doctor|prof)\.?[ \t]+$")
_CIVIL_BEFORE = re.compile(r"(?i)(?<![\w'’-])(?:mr|mrs|ms|miss|mx)\.?[ \t]+$")
_DOCTOR_BEFORE = re.compile(r"(?:^|(?<![\w'’-]))(?:[Dd]r|DR|[Dd]octor|[Pp]rof)\.?[ \t]+$")
_TITLE_WITHIN = re.compile(r"(?i)(?:mr|mrs|ms|miss|mx|dr|doctor|prof)\.?[ \t]+\S")
_BIRTH_BEFORE = re.compile(r"(?i)(?:\bdob|\bd\.o\.b\.?|\bbirth ?date|\bdate of birth|\bborn(?: on)?)[ \t]*[:#]?[ \t]*$")
_AILS = re.compile(r"(?i)[ \t]{1,2}(?:also[ \t]+|now[ \t]+|still[ \t]+)?(?:denie[sd]|complain(?:s|ed)|feels?|felt|went[ \t]+home|has[ \t]+(?:no|had|pain)|"
                   r"had[ \t]+(?:no|a)|presents|presented|returns|returned|takes|took|lives|smokes|drinks|walks|sleeps|eats|tolerates|tolerated)(?![\w/-])")
_CREDENTIAL_AFTER = re.compile(r"(?:,[ ]?|[ ])(?:M\.?D|D\.?O|NP|PA-C|RN|Ph\.?D|FACR|FACP)(?![\w-])")
_INITIALS_BEFORE = re.compile(r"(?<![\w.])(?:[^\W\d_a-z]\.[ ]?){1,2}$")
_ONE_NAME = r"(?P<word>[^\W\d_a-z][^\W\d_A-Z][\w'-]*)"
_CAPITALS_AFTER = re.compile(r"[ ](?P<word>[^\W\d_a-z]{3,})(?![\w'’:-]|[ ][^\W\d_a-z]{2})")      # not "MAY NEED REPEAT LABS"
_WORD_SURNAMES = COMMON_WORDS | {word for word in EPONYMS | MORE_EPONYMS if word.isalpha() and len(word) > 2} - {"still", "down", "child"}
# What a clinical word goes on with: "Heart failure", "Parkinson disease", "Long term", "Young onset".
_GOES_ON = re.compile(r"[ -](?i:" + EPONYM_NOUNS + r"|failure|attacks?|rate|rhythm|murmur|sounds?|block|transplant|surgery|problems?|issues?|trouble|"
                      r"conditions?|cath\w*|health|exam|meds?|term|onset|age|adult|stage|patients?|clinic)(?!\w)")
_NAME_BEFORE, _NAME_AFTER = re.compile(rf"(?<![\w'’-]){_ONE_NAME}[ ]$"), re.compile(rf"[ ]{_ONE_NAME}(?![\w'’:-])")
_SAME_KIN = {"mom": "mother", "mum": "mother", "grandma": "grandmother", "dad": "father", "grandpa": "grandfather", "hubby": "husband"}
NUMBERS = frozenset({"ACCOUNT", "HEALTH_PLAN", "SSN"})             # numbers of one's own beside the record number


@dataclass(frozen=True)
class Place:
    """
    Where a name stands.

    Args:
        kin (frozenset[str]): The family words that name the person ("emergency contact", "husband"); "of" after "wife
            of", where the name can be the patient's too.
        own (bool): True right after a patient label.
        alias (bool): True right after "goes by", "prefers to be called".
        title (bool): True with a title before or in it.
        civil (bool): True when that title is no doctor's.
        doctor (bool): True when it is a doctor's, and no label or family word says more.
        ails (bool): True when the words after it say what a patient says or does ("Lee denies fever"); nobody writes so of
            a doctor without the title.
    """
    kin: frozenset[str] = frozenset()
    own: bool = False
    alias: bool = False
    title: bool = False
    civil: bool = False
    doctor: bool = False
    ails: bool = False


def place_of(text: str, start: int, end: int) -> Place:
    """
    What the words around a name say about it.

    Args:
        text (str): The text of the unit.
        start (int): Where the name starts.
        end (int): Where it ends.

    Returns:
        Place: The family word, label, nickname cue and title beside it. A family word before the name decides first,
            then a label, then a family word after it.
    """
    before = text[max(0, start - 90):start]
    titled = bool(_TITLE_BEFORE.search(before)) or bool(_TITLE_WITHIN.match(text, start, end))
    civil = bool(_CIVIL_BEFORE.search(before)) or text[start:end].casefold().startswith(("mr", "ms", "miss "))
    found, after = _KIN_BEFORE.search(before), _KIN_AFTER.match(text, end, end + 60)
    if not found and _LABEL_BEFORE.search(before):
        return Place(own=True, title=titled, civil=civil)
    if not found and alias_context(text, start):
        return Place(alias=True)
    words = [w for w in (*(found.groupdict().values() if found else ()), after and after["kin"]) if w]
    if not words and _KIN_OF.search(before):
        words = ["of"]
    doctor = not words and bool(_DOCTOR_BEFORE.search(before) or _CREDENTIAL_AFTER.match(text, end))
    return Place(frozenset(_SAME_KIN.get(w, w) for w in (" ".join(w.casefold().split()) for w in words)), title=titled, civil=civil,
                 doctor=doctor, ails=_AILS.match(text, end) is not None or said_of_a_person(text, end))


def whole_mention(text: str, start: int, end: int, index: NameIndex) -> tuple[int, int]:
    """
    One known word of a name together with the word beside it that makes it somebody else's: "Paul Parkinson" and
    "W. Parkinson MD" in the file of Grace Parkinson, "Grace Tanaka" too. Without it "Paul" stayed visible, and the
    surname had the patient's code.

    Args:
        text (str): The text.
        start (int): Where the known word starts.
        end (int): Where it ends.
        index (NameIndex): The names of the file.

    Returns:
        tuple[int, int]: Where the whole name starts and ends; the word itself when nothing beside it is a name.
    """
    given, surname = index.parts_played(text[start:end])
    if surname and (m := _INITIALS_BEFORE.search(text[max(0, start - 8):start])):
        return start - len(m.group()), end
    if surname and (m := _NAME_BEFORE.search(text[max(0, start - 40):start])) and _can_be_a_name(m["word"]):
        return start - len(m.group()), end
    if given and not surname and (m := _NAME_AFTER.match(text, end)) and _can_be_a_name(m["word"]):
        return start, m.end()
    return start, end


def surname_left_out(text: str, start: int, end: int) -> int:
    """
    Where a name ends whose surname is a word of medicine or of every day: "Robert Heart", "Bill Parkinson", "KAREN A MAY".
    The rules for clinical words take such a word off a name; after a title, a family word or a patient label, and with
    nothing behind it that it goes with ("Mary Heart disease"), it is the surname.

    Args:
        text (str): The text.
        start (int): Where the name starts.
        end (int): Where it ends.

    Returns:
        int: The end of the surname; `end` when there is none.
    """
    capitals = text[start:end].isupper() and end - start > 1
    m = (_CAPITALS_AFTER if capitals else _NAME_AFTER).match(text, end)
    if m is None or len(name_key(text[start:end])) != 1 or m["word"].casefold() not in _WORD_SURNAMES:
        return end
    place = place_of(text, start, end)
    if not (place.kin or place.title or place.own) or _GOES_ON.match(text, m.end()) or another_meaning(text, m.start("word"), m.end()):
        return end
    return m.end()


def _can_be_a_name(word: str) -> bool:
    from .chart_patterns import _no_name

    return not _no_name(word) and word.casefold() not in NOT_NAME_VALUES and not word.endswith("ed")


def mention_of(category: str, place: Place, value: str) -> str:
    """
    How a name is looked up.

    Args:
        category (str): Its type.
        place (Place): Where it stands.
        value (str): The name as written.

    Returns:
        str: RELATIVE in a relative's place, LABELLED where the text says it is the patient, "PATIENT" for "Mr. Lee"
            or "Lee denies fever" (never the doctor), "PERSON" for a bare word a model calls the patient (a surname can be the doctor's too),
            else its type.
    """
    if place.kin:
        return RELATIVE
    if category == "DOCTOR":
        return category
    if place.own or place.alias:
        return LABELLED
    if place.civil or place.ails and len(name_key(value)) == 1:
        return "PATIENT"
    return "PERSON" if len(name_key(value)) == 1 and not place.title else category


def number_beside(category: str, text: str, start: int, end: int) -> str | None:
    """
    A record number or a date of birth, in the form two people's are compared in.

    Args:
        category (str): The item's type.
        text (str): The text of the unit.
        start (int): Where the item starts.
        end (int): Where it ends.

    Returns:
        str | None: "mrn 4482913", "dob 3/4/1961", "other" for a number of another kind, None for anything else.
    """
    value = text[start:end]
    if category in ("MRN", "ID"):                # a bare number at the start of a line is an ID
        return "mrn " + re.sub(r"[\W_]", "", value).casefold().lstrip("0")
    if category == "DATE" and _BIRTH_BEFORE.search(text[max(0, start - 30):start]):
        return None if re.search(r"[^\W\d_]", value) else "dob " + "/".join(part.lstrip("0") for part in re.findall(r"\d+", value))
    return "other" if category in NUMBERS else None


def with_numbers(names: Mapping[str, tuple[int, int, int, Named]], numbers: Iterable[tuple[int, int, str]]) -> dict[str, Named]:
    """
    Gives each patient's name the record numbers and dates of birth that stand beside it.

    Args:
        names (Mapping[str, tuple[int, int, int, Named]]): id -> (line, start, end, name), lines counted over the file.
        numbers (Iterable[tuple[int, int, str]]): (line, start, what `number_beside` gives).

    Returns:
        dict[str, Named]: id -> the name. A number belongs to the name before it on its line (to the one after it where
            the line starts with the number), and on a line without a name to the last labelled patient above.
    """
    out = {name_id: name for name_id, (_, _, _, name) in names.items()}
    lines: dict[int, tuple[list, list]] = {}
    for name_id, (line, start, end, name) in sorted(names.items(), key=lambda item: item[1][:2]):
        if name.category != "DOCTOR" and not name.kin:
            lines.setdefault(line, ([], []))[0].append((start, end, name_id))
    for line, start, number in sorted(numbers):
        lines.setdefault(line, ([], []))[1].append((start, number))
    labelled = None                                                   # the last labelled patient
    for _, (people, beside) in sorted(lines.items()):
        leads = bool(beside and people) and beside[0][0] < people[0][0]
        for n, (start, end, name_id) in enumerate(people):
            left = people[n - 1][1] if n else -1
            right = people[n + 1][0] if n + 1 < len(people) else float("inf")
            mine = {number for at, number in beside if (left <= at < start if leads else end <= at < right)}
            out[name_id] = replace(out[name_id], numbers=out[name_id].numbers | mine)
            labelled = name_id if out[name_id].own else labelled
        if beside and not people and labelled is not None:
            out[labelled] = replace(out[labelled], numbers=out[labelled].numbers | {number for _, number in beside})
    return out


def never_the_patient(place: Place) -> bool:
    """True for a name in a relative's or a companion's place, whatever a model called it."""
    return bool(place.kin - {"of"})
