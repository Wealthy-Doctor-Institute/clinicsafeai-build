"""The one form of a text the detectors read (F-03, F-12).

Two files that look the same can hold different characters: "é" as one character or as "e" and an accent, a space that
does not break, a curly apostrophe, full-width digits. Detection reads one form of them all, so no rule has to know the
others, and every place in that form leads back to whole letters of the text as the file wrote it. What is not replaced
is shared as written: the plain form is read, never written.
"""

from __future__ import annotations

import re
import unicodedata
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from functools import lru_cache

_VARIATION = frozenset(chr(c) for c in range(0xFE00, 0xFE10)) | {"\u034f"}
_SIGNS = dict.fromkeys("‘’‚‛ʼʻ′´`", "'") | dict.fromkeys("“”„‟″", '"') | dict.fromkeys("\u2010\u2011", "-") | {"\r": "\n"}

# Letters that are their own plain form unless a mark follows: most of a text is copied in such runs.
_PLAIN = (r"\x00-\x0c\x0e-\x5f\x61-\x7f\u00c0-\u024f\u0388-\u03ff\u0400-\u0481\u048a-\u052f\u1e00-\u1eff"
          r"\u05d0-\u05ea\u0621-\u064a\u3001\u3002\u3040-\u3096\u30a1-\u30fa\u3400-\u9fff\uac00-\ud7a3")
_MOST_MARKS = 32                  # of one letter; what follows them is looked at no further
_RUN = re.compile(rf"[{_PLAIN}]+(?![^{_PLAIN}])")

# Cyrillic and Greek letters that look like Latin ones. Inside a word that also has Latin letters they
# are a typing or copying accident ("Mаria" with a Cyrillic а), so the word is read as Latin.
_LOOKALIKE = str.maketrans("аеорсухіјѕһАВЕКМНОРСТХІЈЅοανρτικυΑΒΕΖΗΙΚΜΝΟΡΤΥΧ",
                           "aeopcyxijshABEKMHOPCTXIJSoavptikuABEZHIKMNOPTYX")
_GREEK_OR_CYRILLIC = re.compile("[\u0370-\u04ff]")
_WORD = re.compile(r"[^\W\d_]+")


@lru_cache(maxsize=4096)
def invisible(ch: str) -> bool:
    """A character that is drawn nowhere: zero-width spaces and joiners, soft hyphens, direction marks, tags."""
    return unicodedata.category(ch) == "Cf" or ch in _VARIATION


@lru_cache(maxsize=4096)
def _joins(ch: str) -> bool:
    """A mark that belongs to the letter before it, or the later part of a Korean syllable."""
    return unicodedata.category(ch)[0] == "M" or "\u1160" <= ch <= "\u11ff"


def _wide(ch: str) -> str:
    """Full-width and mathematical letters, digits and signs as the plain ones ("４４８" -> "448", "𝐌𝐚𝐫𝐢𝐚" -> "Maria")."""
    if "\uff01" <= ch <= "\uff5e" or "\U0001d400" <= ch <= "\U0001d7ff":
        plain = unicodedata.normalize("NFKC", ch)
        if len(plain) == 1 and plain.isascii():
            return plain
    return ch


def _usual(ch: str) -> str:
    """One character as most files write it: a plain space, apostrophe, quote, hyphen, digit or letter."""
    ch = _wide(ch)
    kind = unicodedata.category(ch)
    return _SIGNS.get(ch) or (" " if kind == "Zs" else str(unicodedata.decimal(ch)) if kind == "Nd" else ch)


@lru_cache(maxsize=4096)
def _letter(written: str) -> str:
    """A letter and its marks in plain form. Marks that no single character holds are left out where the letter is
    known without them (a cased letter, a digit), so "ọ́" or a struck-out "4" does not end a name or a number."""
    plain = "".join(map(_usual, unicodedata.normalize("NFC", written)))
    known = plain[0].isdigit() or plain[0].lower() != plain[0].upper()
    return plain[0] if known else plain


def _letter_at(text: str, at: int) -> tuple[str, int]:
    """The letter that starts at `at` without invisible characters, and where it ends with its last mark."""
    if text.startswith("\r\n", at):
        return "\n", at + 2
    letter, end = text[at], at + 1
    if text[end:end + 1].isascii() or unicodedata.category(letter) == "Cc":
        return letter, end                           # nothing follows that could belong to it
    parts = [letter]
    for i in range(end, len(text)):
        if invisible(text[i]):
            continue
        if not _joins(text[i]):
            break
        parts.append(text[i])
        end = i + 1
    return "".join(parts), end


def _latin(text: str) -> str:
    def fix(m: re.Match) -> str:
        word = m.group(0)
        if any("a" <= c.lower() <= "z" for c in word) and _GREEK_OR_CYRILLIC.search(word):
            return word.translate(_LOOKALIKE)
        return word
    return _WORD.sub(fix, text) if _GREEK_OR_CYRILLIC.search(text) else text


@dataclass(frozen=True)
class Places:
    """
    Where the characters of a plain text stand in the text as written.

    Attributes:
        written (str): The text as the file wrote it.
        starts (Sequence[int]): Per plain character, where its letter starts in `written`.
        ends (Sequence[int]): Per plain character, where its letter ends, accents included.
        removed (int): How many invisible characters `written` holds.
    """
    written: str = field(repr=False)
    starts: Sequence[int]
    ends: Sequence[int]
    removed: int = 0

    def __getitem__(self, at: int) -> int:
        return self.starts[at] if at < len(self.starts) else len(self.written)

    def original(self, start: int, end: int) -> tuple[int, int]:
        """The place in `written` of the plain characters start..end: whole letters, never a part of one."""
        return (self.starts[start], self.ends[end - 1]) if end > start else (self[start], self[start])

    def normalized(self, start: int, end: int) -> tuple[int, int]:
        """The plain characters of a place in `written`; a letter it touches counts whole."""
        return bisect_right(self.ends, start), bisect_left(self.starts, end)

    def as_written(self, start: int, end: int) -> str:
        """The plain characters start..end as the file wrote them, without invisible characters."""
        a, b = self.original(start, end)
        return self._visible(self.written[a:b])

    def rewrite(self, pieces: Iterable[tuple[int, int, str | None]]) -> str:
        """
        The text as written with some places replaced, without invisible characters: they can hold text nobody sees.

        Args:
            pieces (Iterable[tuple[int, int, str | None]]): Plain start and end, in order, and the new text, or
                None to leave the place as written.

        Returns:
            str: The text to share.
        """
        out, at = [], 0
        for start, end, new in pieces:
            if new is None:
                continue
            a, b = self.original(start, end)
            out += [self._visible(self.written[at:max(a, at)]), new]
            at = max(b, at)
        return "".join(out) + self._visible(self.written[at:])

    def _visible(self, text: str) -> str:
        return text if not self.removed or text.isascii() else "".join(ch for ch in text if not invisible(ch))


def normalize_text(text: str) -> tuple[str, int, Places]:
    """
    The plain form of a text: composed accents, plain spaces, apostrophes, quotes, hyphens and digits, "\\n" line ends,
    Latin letters for look-alikes inside a Latin word, and no invisible characters.

    Args:
        text (str): The text as the file wrote it.

    Returns:
        tuple[str, int, Places]: The plain text (`text` itself when nothing changes), the number of invisible
            characters left out, and where each character stands in `text`.
    """
    same = Places(text, range(len(text)), range(1, len(text) + 1))
    if text.isascii() and not {"\r", "`"} & set(text):
        return text, 0, same
    out: list[str] = []
    starts, ends = array("q"), array("q")
    at = removed = 0
    grouped = False                                  # whether a letter takes more than one character of the file
    while at < len(text):
        if run := _RUN.match(text, at):
            out.append(run.group())
            starts.extend(range(at, run.end()))
            ends.extend(range(at + 1, run.end() + 1))
            at = run.end()
            continue
        if invisible(text[at]):
            removed, at = removed + 1, at + 1
            continue
        letter, end = _letter_at(text, at)
        grouped = grouped or end - at > 1
        if letter != "\n":
            removed += end - at - len(letter)
        plain = _letter(letter[:_MOST_MARKS])
        out.append(plain)
        for _ in plain:
            starts.append(at)
            ends.append(end)
        at = end
    plain_text = _latin("".join(out))
    if plain_text == text and not grouped:
        return text, 0, same
    return plain_text, removed, Places(text, starts, ends, removed)


def stored_form(written: str) -> str:
    """A value as the vault has always been given it: plain letters and digits, and the file's own accents, spaces and
    apostrophes, so a value stored by an earlier version keeps its code and Restore names writes what the file wrote."""
    return _latin("".join(map(_wide, written)))
