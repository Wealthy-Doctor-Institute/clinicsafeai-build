"""Decoding of text files (R3.2): UTF-8 with or without a byte-order mark, UTF-16 with a mark,
then Windows-1252 with a warning, where the letters are those of a Western language. Used by the TXT and CSV adapters.

And one line break for every type of file (D-65): the rules know "\\n" only, so whatever ends a line on a screen, and
for `str.splitlines` in the TXT adapter, is written as "\\n" before they see it."""

from __future__ import annotations

import codecs
import re

CP1252_WARNING = ("This file is not saved as UTF-8. It was read as Windows text; "
                  "please check that accented letters look right.")
UTF16_WARNING = "This file is saved as UTF-16. It was converted for checking."
# Four letters in a row that are none of English: in a Western language that is rare, in Chinese, Korean, Russian or Greek every word.
_FOREIGN_WORD = re.compile(rb"[\x80-\xff]{4,}")
_LETTER = re.compile(rb"[\xc0-\xff]")
_BREAKS = str.maketrans(dict.fromkeys("\r\v\f\x1c\x1d\x1e\x85\u2028\u2029", "\n"))


def same_breaks(text: str) -> str:
    """`text` with every line break as "\\n" and as many characters as before, for a text whose positions are used: a
    "\\r\\n" becomes a space and a "\\n"."""
    return text.replace("\r\n", " \n").translate(_BREAKS)


def plain_breaks(text: str) -> str:
    """`text` with every line break as one "\\n"."""
    return same_breaks(text.replace("\r\n", "\n"))


def _another_script(data: bytes) -> bool:
    """Whether a file that is not UTF-8 is written in letters Windows-1252 does not have, such as Chinese saved by an older program.
    Read as Windows text a name would be a row of accented letters that nobody knows for a name and anybody can turn back."""
    letters = len(_LETTER.findall(data))
    in_words = sum(n for word in _FOREIGN_WORD.finditer(data) if (n := len(_LETTER.findall(word.group(0)))) >= 2)
    return in_words > 0.3 * letters


def decode(data: bytes) -> tuple[str | None, list[str]]:
    """Returns (text, warnings). The text is None when the bytes are not readable text."""
    if data.startswith(codecs.BOM_UTF8):
        candidates = [("utf-8-sig", None)]
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        candidates = [("utf-16", UTF16_WARNING)]
    else:
        candidates = [("utf-8", None), ("cp1252", CP1252_WARNING)]
    for encoding, warning in candidates:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" in text or (encoding == "cp1252" and _another_script(data)):
            return None, []                     # binary data, not text; or letters that would be read wrong
        return text, [warning] if warning else []
    return None, []
