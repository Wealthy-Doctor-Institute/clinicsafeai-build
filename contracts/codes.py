"""Codes in text that comes back from an AI service or a person (R7.2): the one place that reads them, used by the vault
for pasted text and by `documents/` for files. Standard library only, like the rest of this folder.

The type and the six characters say which code it is; the case, the dash, the brackets and the marks around them are only
how somebody wrote it. So a code is read by its type and characters, character for character, and everything that reads as
one is either replaced or listed for the user. Nothing is passed over, and nothing is guessed.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from itertools import accumulate

from .findings import TOKEN_PATTERN, TOKENIZED_CATEGORIES

_TOKEN = re.compile(TOKEN_PATTERN)
_READ_AS = str.maketrans("ILO", "110")                      # letters a code never has, for the digits they look like
# What may stand between the parts of a code: spaces, the marks Markdown escapes and emphasises with, invisible characters.
_MARK = r"\s\\*`~_\u00ad\u200b-\u200f\u2060\ufeff"
_DASH = r"\-\u2010-\u2015\u2212\ufe58\ufe63\uff0d"           # the hyphen, and what word processors write for it
_OPEN, _CLOSE = r"\\{0,4}[\[\uff3b\u3010]", r"\\{0,4}[\]\uff3d\u3011]"
_TYPE = "|".join(sorted(TOKENIZED_CATEGORIES, key=len, reverse=True)).replace("_", rf"[\\ _{_DASH}]{{1,3}}")
_BETWEEN = rf"[{_MARK}{_DASH}:#]{{1,12}}"
_WHOLE = re.compile(rf"{_OPEN}[{_MARK}]{{0,8}}({_TYPE}|[A-Z_]{{2,24}}?)({_BETWEEN})((?:[0-9A-Z][{_MARK}]{{0,2}}){{6}})"
                    rf"[{_MARK}]{{0,8}}{_CLOSE}", re.IGNORECASE)
# A code that lost a bracket, both or a character.
_FIRST = "".join(sorted({kind[0] for kind in TOKENIZED_CATEGORIES}))       # looked at first: a long text is read 3 times as fast
_LOOSE = re.compile(rf"(?=[{_FIRST}\\\[\uff3b\u3010])(?<![0-9A-Z])({_OPEN}[{_MARK}]{{0,8}})?(?P<type>{_TYPE})({_BETWEEN})(?P<code>[0-9A-Z]{{3,9}})"
                    rf"(?:([{_MARK}]{{0,8}}{_CLOSE})|(?![0-9A-Z]|[{_MARK}]{{0,8}}{_CLOSE}))", re.IGNORECASE)
_HAS_DASH = re.compile(f"[{_DASH}]")
# An address of the internet or of another computer, however it is written: a browser takes "\\\\" for "//" and "https:x" for "https://x".
# Two backslashes right before a code are an escaped bracket, unless more of a path follows the code.
_BRACKETS = r"[\[\uff3b\u3010]", r"[\]\uff3d\u3011]"
_ADDRESS = re.compile(rf"(?:[\\/]{{2}}(?<!\\\\)|\\\\(?!{_BRACKETS[0]}))[^\s\\/]|\\\\(?={_BRACKETS[0]}[^\s\"'<>]{{1,60}}{_BRACKETS[1]}[^\s\"'<>\\/]*[\\/])"
                      r"|\b(?:https?|ftps?|file|wss?)[:&%]|\bwww\.", re.IGNORECASE)
_ADDRESS_ENDS = re.compile(r"[\s\"'<>]")
_IN_TAG = re.compile(r"<[^<>]*")


@dataclass(frozen=True)
class WrittenCode:
    """A piece of text that is a code, or may be one."""

    start: int
    end: int
    written: str                  # as the user is shown it when it is left
    token: str | None             # the code it reads as, None when it is not a whole one
    sure: bool                    # it can be nothing else: replaced when the code is held
    listed: bool                  # anybody would take it for a code: listed when it is left, held or not
    bracketed: bool


def _has(code: str, kind: Callable[[str], bool]) -> bool:
    return any(kind(ch) for ch in code)


def _token(kind: str, code: str) -> str | None:
    token = f"[{re.sub('[^A-Z]+', '_', kind.upper()).strip('_')}-{code.upper().translate(_READ_AS)}]"
    return token if _TOKEN.fullmatch(token) else None


def _looks_issued(kind: str, code: str, token: str | None) -> bool:
    """Capitals with a digit and a letter, as the vault writes them: "ID-123456" and "PATIENT-DRIVEN" are ordinary text."""
    return (token is not None and len(code) == 6 and kind.isupper() and code == code.upper()
            and _has(code, str.isdigit) and _has(code, str.isalpha))


def _whole(match: re.Match) -> WrittenCode | None:
    """A code between brackets. Without its dash, or with spaces among its characters, it has to show a digit: "[patient
    denies]" is no code."""
    kind, between, spread = match.groups()
    code = re.sub(r"[^0-9A-Za-z]", "", spread)
    token = _token(kind, code)
    known = re.sub("[^A-Z]+", "_", kind.upper()).strip("_") in TOKENIZED_CATEGORIES
    if _HAS_DASH.search(between) and not re.search(r"\s\S", spread):
        listed = known or _TOKEN.fullmatch(match.group(0)) is not None
    elif _has(code, str.isdigit):
        listed = known and _looks_issued(kind, code, token)
    else:
        return None
    return WrittenCode(match.start(), match.end(), match.group(0), token, True, listed, True)


def _loose(match: re.Match) -> WrittenCode | None:
    """A code without its brackets is that code when it has a digit and a letter, which no word and no number has; one in
    ten has none, and is listed when it is held. One bracket, or another length, says that something was lost: listed,
    never replaced."""
    opened, kind, between, code, closed = match.groups()
    token = _token(kind, code) if len(code) == 6 else None
    written = match.group(0).strip()
    if "\n" in between or "\r" in between:
        return None
    if not _HAS_DASH.search(between):
        if len(code) != 6 or not _has(code, str.isdigit):
            return None
        listed = _looks_issued(kind, code, token)
    elif opened or closed:
        listed = _has(code, str.isdigit) or code.isupper()
    elif token is None:
        return None
    else:
        listed = _looks_issued(kind, code, token)
    sure = not opened and not closed and _has(code, str.isdigit) and _has(code, str.isalpha)
    return WrittenCode(match.start(), match.end(), written, token, sure, listed, False)


def _loose_codes(text: str) -> Iterator[WrittenCode]:
    at = 0
    while match := _LOOSE.search(text, at):
        code = _loose(match)
        at = match.end() if code else match.end("type")     # "PATIENT MRN-7K3Q9F": the second word starts the code
        if code:
            yield code


def read_codes(text: str) -> list[WrittenCode]:
    """
    Every piece of a text that is a code or may be one, in the order they stand there.

    Args:
        text (str): Text that came back, or any other text.

    Returns:
        list[WrittenCode]: Read by type and characters, whatever the case, the dash, the brackets and the marks.
    """
    found: list[WrittenCode] = []

    def taken(match: re.Match) -> str:
        code = _whole(match)
        if code is None:
            return match.group(0)
        found.append(code)
        return "\0" * len(match.group(0))                   # not read a second time

    rest = _WHOLE.sub(taken, text)
    return sorted([*found, *_loose_codes(rest)], key=lambda c: c.start)


def canonical_token(written: str) -> str | None:
    """The code as issued that a piece of text with both brackets stands for, None when it is not a whole code."""
    match = _WHOLE.fullmatch(written.strip())
    code = _whole(match) if match else None
    return code.token if code else None


def tokens_in(text: str) -> list[str]:
    """Every code in `text`, as issued, in order of first appearance."""
    return list(dict.fromkeys(code.token for code in read_codes(text) if code.token))


def has_address(text: str) -> bool:
    """Whether a text names a place on the internet or on another computer."""
    return _ADDRESS.search(text) is not None


def _addresses(text: str) -> list[tuple[int, int]]:
    """Where a text holds addresses: each up to its first space, and the whole of a tag or "<...>" with one in it."""
    spans: list[tuple[int, int]] = []
    for mark in _ADDRESS.finditer(text):
        if not spans or mark.start() >= spans[-1][1]:
            end = _ADDRESS_ENDS.search(text, mark.end())
            spans.append((mark.start(), end.start() if end else len(text)))
    if spans and "<" in text:
        spans += [tag.span() for tag in _IN_TAG.finditer(text) if has_address(tag.group(0))]
    return sorted(spans)


def _outside(spans: list[tuple[int, int]]) -> Callable[[WrittenCode], bool]:
    """Whether a code stands in none of the spans, asked in the order of the text."""
    starts, ends = [a for a, _ in spans], list(accumulate((b for _, b in spans), max))
    return lambda code: not (at := bisect_right(starts, code.start)) or ends[at - 1] <= code.start


def code_swaps(text: str, value_of: Callable[[str], str | None],
               allowed: Callable[[WrittenCode], bool] = lambda code: True) -> tuple[list[tuple[int, int, str]], list[str]]:
    """
    What to replace in a text, and what stays. A code inside an address stays: whoever wrote the text could have a name
    sent out with it, by a picture that is fetched when the text is shown (invariant 1, D-77).

    Args:
        text (str): The text with codes.
        value_of (Callable[[str], str | None]): The value of a code as issued; None when it is not held or not clear.
        allowed (Callable[[WrittenCode], bool]): False where a value cannot stand; the code is then left and listed.

    Returns:
        tuple[list[tuple[int, int, str]], list[str]]: (start, end, value) in order, and each piece that is left, as written.
    """
    swaps: list[tuple[int, int, str]] = []
    left: dict[str, None] = {}
    codes = read_codes(text)
    outside = _outside(_addresses(text)) if codes else None
    for code in codes:
        value = value_of(code.token) if code.token else None
        if value is not None and code.sure and outside(code) and allowed(code):
            swaps.append((code.start, code.end, value))
        elif code.listed or value is not None:
            left[code.written] = None
    return swaps, list(left)


def restore_codes(text: str, value_of: Callable[[str], str | None]) -> tuple[str, int, list[str]]:
    """`text` with every code `value_of` knows replaced by its value: (text, codes replaced, pieces left as they are).
    A code that was escaped or emphasised inside its brackets loses those marks with it."""
    swaps, left = code_swaps(text, value_of)
    return swapped(text, swaps), len(swaps), left


def swapped(text: str, swaps: list[tuple[int, int, str]]) -> str:
    """`text` with each (start, end, new text) put in; they are in order and do not overlap."""
    out, at = [], 0
    for start, end, new in swaps:
        out += text[at:start], new
        at = end
    return "".join([*out, text[at:]])
