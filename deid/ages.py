"""Ages over 89 (Safe Harbor C, 45 CFR 164.514(b)(2)(i)(C)): how they are written, and how an age is read.

Every part that asks whether a file shows an age over 89 asks `over_89`, whichever detector or person found the
age and however it is written: "91", "ninety-one", "late nineties", "nonagenarian".
"""

from __future__ import annotations

import re

_ONES = "one two three four five six seven eight nine".split()
_TEENS = "ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_FIRST = "first second third fourth fifth sixth seventh eighth ninth".split()
_TENTH = "tenth eleventh twelfth thirteenth fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split()

_VALUE = {word: n for words, first in ((_ONES, 1), (_TEENS, 10), (_FIRST, 1), (_TENTH, 10)) for n, word in enumerate(words, first)}
_VALUE |= {spelled: 10 * n for n, word in enumerate(_TENS, 2) for spelled in (word, word[:-1] + "ies", word[:-1] + "ieth")}
_VALUE |= {"septuagenarian": 70, "octogenarian": 80, "nonagenarian": 90, "centenarian": 100, "supercentenarian": 110}


def _any(*words: str) -> str:
    return "(?:" + "|".join(words) + ")"


# -- an age of 90 to 120 in a pattern, for (?i:...) ----------------------------------------------------------------
OLD = r"(?:9\d|1[01]\d|120)"
OLD_IN_WORDS = (rf"(?:ninety(?:[- ]{_any(*_ONES, "something", "plus")})?|(?:one|a)[- ]hundred(?:[- ](?:and[- ])?{_any(*_ONES, *_TEENS)})?)"
                r"(?!\w)")
OLD_IN_ORDER = (rf"(?:ninetieth|ninety[- ]{_any(*_FIRST)}|(?:(?:one|a)[- ])?hundred(?:th|[- ](?:and[- ])?{_any(*_FIRST, *_TENTH)}))")
OLD_DECADE = r"(?:(?:early|mid|middle|late|upper)[- ](?:to[- ](?:mid|late)[- ])?)?(?:nineties|90['’]?s)(?!\w)"
OLD_NOUN = r"(?:(?:(?:semi-?)?super-?)?centen[ae]rian|non[aeo]gen[ae]rian)s?"

_SAID = re.compile(rf"(?i)(?<![\w.]){_any(OLD_DECADE, OLD_IN_ORDER, OLD_IN_WORDS, OLD_NOUN)}")
_FIGURE = re.compile(r"(?<!\d)\d[OolI](?!\w)|\d{1,3}(?![\d./])")     # "9l": text recognition (deid/misread.py)
# "91 days", "90 degrees", "ninety percent": a number, but no count of years.
_OTHER_UNIT = re.compile(r"[ ]?[%°]|[- ]?(?i:degrees?|deg|percent|mg|mcg|kg|kilos?|ml|cm|mm|lbs?|pounds?|units?|mmhg|bpm|minutes?|hours?|days?|weeks?|wks?|months?)(?!\w)")
_DECADE_OF_MANY = re.compile(r"(?i)\bthe[ ]$")           # "moved in the nineties", "sats in the 90s"


def read_age(value: str) -> int | None:
    """
    The age a piece of text says, in years.

    Args:
        value (str): The text, such as "91", "9l" (text recognition), "ninety-one", "late 90s" or "tenth decade".

    Returns:
        int | None: The age, the lowest one for a decade; None when none can be read.
    """
    decade = re.search(r"(?i)\bdecade\b", value) is not None
    figure = re.search(r"\d[OolI](?!\w)|\d{1,3}", value)
    if figure:
        age = int(figure.group().translate(str.maketrans("OolI", "0011")))
        return 10 * (age - 1) if decade else age
    age = None
    for word in re.findall(r"[a-z]+", value.casefold()):
        if word.startswith("hundred"):
            age = 100 * (age or 1)
        elif (n := _VALUE.get(re.sub(r"non[aeo]gen[ae]r", "nonagenar", word).replace("nerian", "narian").removesuffix("s"), _VALUE.get(word))) is not None:
            age = (age or 0) + n
    return 10 * (age - 1) if decade and age else age


def over_89(value: str) -> bool:
    """
    Whether text that was found to be an age stands for one over 89. An age that cannot be read counts as one: it
    is hidden, and the years of the file with it.

    Args:
        value (str): The words of a finding of the type AGE.

    Returns:
        bool: False only when an age of 89 or under can be read.
    """
    age = read_age(value)
    return age is None or age > 89


def age_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    """
    The part of a finding that says the age: "ninety-one" of "Aged ninety-one woman".

    Args:
        text (str): The text the finding is in.
        start (int): Its first character.
        end (int): The character after it.

    Returns:
        tuple[int, int] | None: The part, the whole finding when nothing in it can be told apart; None when the
            number in it is part of a longer one or counts something else than years ("91 days", "90 degrees").
    """
    m = _SAID.search(text, start, end) or _FIGURE.search(text, start, end)
    if m is None:
        return start, end
    if text[m.start() - 1:m.start()].isdigit() or _OTHER_UNIT.match(text, m.end()):
        return None                                      # "974" of "1974", "90s" of "1990s"
    return m.span()


def decade_of_many(text: str, start: int, end: int) -> bool:
    """Whether "nineties" at this place is a time or a range of values, not one person's age: "in the nineties"."""
    return re.fullmatch(rf"(?i){OLD_DECADE}", text[start:end]) is not None and _DECADE_OF_MANY.search(text[max(0, start - 8):start]) is not None
