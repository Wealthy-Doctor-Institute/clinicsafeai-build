"""Text that a scanner or a hurried hand damaged: letters standing for figures in dates and numbers ("O7/11/1952",
"2l7-555-0l64"), figures standing for letters in names ("R0sa De1gado", "0kafor") (R4.4, 2026-12-22).

`mended` puts such words right one character for one, so every offset still points at the same place. The rules
read a damaged line a second time as mended (deid/recognizers.py), and what they find there that touches a mended
character counts for the text as it stands. Nothing is ever written back: the text itself is not changed.
"""

from __future__ import annotations

import re

_FIGURE_FOR = str.maketrans("OolI|SBZ", "00111582")
_LETTER_FOR = str.maketrans("01589", "olsbg")
_FIRST_LETTER_FOR = {"0": "O", "1": "I", "5": "S", "8": "B"}
_CAPITAL_FOR = str.maketrans("01", "OI")

# A run of figures with letters that look like figures in it, in up to five parts.
_NUMBER = re.compile(r"(?<![^\W_])[\dOolI|SBZ]{1,14}(?:[/.-][\dOolI|SBZ]{1,14}){0,4}(?![^\W_])")
# A word of letters with a figure in it or in front of it.
_WORD = re.compile(r"(?<![\w.-])(?:[0158](?=[a-z]{3})|[^\W\d_])(?:[^\W\d_]|[01589](?![.\d])){2,24}(?!\w)")
_MONTHS = {"0ct": "Oct", "N0v": "Nov", "5ep": "Sep", "5ept": "Sept", "Au9": "Aug", "Ju1": "Jul"}
_MONTH = re.compile(r"(?<!\w)(?:" + "|".join(_MONTHS) + r")(?=[. ,-]{1,2}\d)")
_AMOUNT = re.compile(r"[0158](?:days?|weeks?|wks?|months?|years?|yrs?|hours?|hrs?|mins?|tabs?|caps?|units?|puffs?|times|drops?|doses?|pills?)")
_AGE = re.compile(r"(?i)(?:(?<=\bage )|(?<=\baged ))[1-9][OolI]\b|\b[1-9][OolI](?=[ -]?(?:years?|yrs?|yo|y/o)\b)")


def _mend_number(m: re.Match) -> str:
    value = m.group()
    figures = sum(ch.isdigit() for ch in value)
    parts = sum(ch.isalnum() or ch == "|" for ch in value)
    if figures == parts or figures < 2 or parts < 3 or figures * 2 < parts:
        return value                                     # sound, or a code of its own ("B12", "SOB")
    return value.translate(_FIGURE_FOR)


def _mend_word(m: re.Match) -> str:
    value = m.group()
    figures = sum(ch.isdigit() for ch in value)
    if not figures or figures > 3 or _AMOUNT.fullmatch(value):
        return value
    small, large = sum(ch.islower() for ch in value), sum(ch.isupper() for ch in value)
    if small >= 2 and small + large >= 3 and small > figures and large <= 2:
        return _FIRST_LETTER_FOR.get(value[0], value[0]) + value[1:].translate(_LETTER_FOR)
    if large >= 4 and not small and figures == 1 and value[-1] != "1":
        return value.translate(_CAPITAL_FOR)             # "DELGAD0"
    return value


def mended(text: str) -> str:
    """The text with misread words and numbers put right, character for character."""
    text = _NUMBER.sub(_mend_number, text)
    text = _AGE.sub(lambda m: m.group().translate(_FIGURE_FOR), text)
    return _WORD.sub(_mend_word, _MONTH.sub(lambda m: _MONTHS[m.group()], text))


def mended_lines(text: str) -> list[tuple[int, int, str]]:
    """(offset, lead, line) of every damaged line, mended: a place in `line` is `offset` further on in the text, and
    the first `lead` characters are the header of the table a damaged row is in."""
    whole = mended(text)
    if whole == text:
        return []
    out, at, header, columns = [], 0, "", 0
    for line, sound in zip(whole.split("\n"), text.split("\n")):
        cells = line.count("\t")
        if cells != columns:
            header, columns = line, cells                # the first row of a table
        if line != sound:
            lead = header + "\n" if cells and line != header else ""
            out.append((at - len(lead), len(lead), lead + line))
        at += len(sound) + 1
    return out
