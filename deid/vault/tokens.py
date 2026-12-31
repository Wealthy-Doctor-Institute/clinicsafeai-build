"""Re-identification tokens (spec 9.1, 9.2; SEC-5; 45 CFR 164.514(c)(1)).

A token is `[<CATEGORY>-<6 chars>]` with characters drawn from Crockford Base32 by `secrets`.
It is never computed from the identifier: no hash, no HMAC, no encryption of the value. The same
identifier gets the same token only because the vault looks it up by its normalized value.
"""

from __future__ import annotations

import re
import secrets
import unicodedata

from collections.abc import Callable

from contracts import TOKEN_PATTERN, TOKENIZED_CATEGORIES

from ..names import full_key

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"        # Crockford Base32: no I, L, O, U
TOKEN_LENGTH = 6
TOKEN_RE = re.compile(TOKEN_PATTERN)

# Lookup keys ignore formatting: digits only for numbers that are written many ways; letters and
# digits for identifiers that may contain letters, so "XJ123" and "BCB123" stay distinct.
_DIGITS_ONLY = {"PHONE", "FAX", "SSN"}
_ALNUM_ONLY = {"MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID", "IP"}


def list_key(text: str) -> str:
    """The key a word-list entry or a remembered decision is looked up by (D-47, D-53): spaces
    collapsed, lower case. One function, so the vault, the service and the engine compare alike."""
    return " ".join(str(text).split()).lower()


def person_key(value: str) -> str | None:
    """
    Lookup key of a person across files (D-54, D-70, contract 0.13.0).

    Given names first and surname last, without titles, credentials, accents or case, so
    "Lee, Sarah MD" and "Dr. Sarah Lee" are one person. Initials and a generational suffix are
    part of it: "John A. Smith", "John B. Smith" and "John Smith" are three keys, because nothing
    in two files says that they are one person. The key is only ever looked up in the vault; a
    token is never made from it.

    Args:
        value (str): A name as written, or the full name the linker gave it.

    Returns:
        str | None: "sarah lee" or "john smith ^a", or None for a name too weak to join across
        files: one word or initials alone.
    """
    key = full_key(value)
    return " ".join(key) if len(key) > 1 and key[1][0] not in "^~" else None


# The key 1.5.0 to 1.7.0 stored for a name: without initials, "V", and words that are also a title or a degree.
_LEFT_OUT = frozenset(
    "mr mrs ms miss mx dr prof sir madam mister doctor señor señora señorita sra srta don doña monsieur madame mademoiselle mme mlle "
    "herr frau signor signora signorina senhor senhora md do np pa pa-c rn lpn aprn dnp phd facr facp dds dmd pharmd od dpm mph mba "
    "crnp fnp fnp-c pac jr sr ii iii iv v".split())
_ENDS = re.compile(r" ~(?:jr|sr|ii|iii|iv)$")


def stored_keys(key: str) -> tuple[str, str]:
    """
    The keys a vault can hold a person under: today's, and the one an earlier version wrote (D-70).

    Args:
        key (str): What `person_key` gives.

    Returns:
        tuple[str, str]: Both; the second also stands for other people, so whoever looks it up compares the name
            that was written.
    """
    ends = _ENDS.search(key)
    words = [w for w in key.split() if w[0] not in "^~" and w not in _LEFT_OUT]
    return key, " ".join(words) + (ends.group() if ends else "")


def new_token(category: str) -> str:
    return f"[{category}-{''.join(secrets.choice(ALPHABET) for _ in range(TOKEN_LENGTH))}]"


def normalize_value(category: str, value: str) -> str:
    """Lookup key for (category, value): NFC, casefold, collapsed whitespace, no surrounding
    punctuation; identifiers and phone numbers reduced to their significant characters."""
    text = unicodedata.normalize("NFC", value).casefold()
    if category in _DIGITS_ONLY and (digits := re.sub(r"\D", "", text)):
        return digits
    if category in _ALNUM_ONLY and (alnum := "".join(ch for ch in text if ch.isalnum())):
        if category == "MRN" and alnum.isdigit() and len(alnum.lstrip("0")) >= 4:
            return alnum.lstrip("0")         # "04482913" on an old chart is record number 4482913
        return alnum
    text = " ".join(text.split())
    start, end = 0, len(text)
    while start < end and not text[start].isalnum():
        start += 1
    while end > start and not text[end - 1].isalnum():
        end -= 1
    return text[start:end]


# -- codes in text that comes back (R7.2) -----------------------------------------------------------
# An AI answer, or a person retyping it, may change a code's case or spacing, or write a letter the
# codes never use for the digit it looks like (O for 0, I or L for 1). Such a code is still that
# code: the six characters are compared as written, never guessed.
_LOOSE_RE = re.compile(r"\[[ \t]*([A-Za-z_]{2,24})[ \t]*-[ \t]*([0-9A-Za-z]{6})[ \t]*\]")
_READ_AS = str.maketrans("ILO", "110")
_CATEGORY_WORDS = "|".join(sorted(TOKENIZED_CATEGORIES, key=len, reverse=True))
# What is left of a code that lost a bracket or a character: reported, never restored.
_BROKEN_RE = re.compile(rf"(?<![0-9A-Za-z\[])(\[[ \t]*)?({_CATEGORY_WORDS})[ \t]*-[ \t]*([0-9A-Za-z]{{3,9}})"
                        rf"([ \t]*\])?(?![0-9A-Za-z\]])", re.IGNORECASE)


def canonical_token(written: str) -> str | None:
    """The code a piece of text stands for when only its case, its spacing or a look-alike letter
    differs from the code as issued; None when it is not a whole code."""
    match = _LOOSE_RE.fullmatch(written.strip())
    if not match:
        return None
    token = f"[{match.group(1).upper()}-{match.group(2).upper().translate(_READ_AS)}]"
    return token if TOKEN_RE.fullmatch(token) else None


def tokens_in(text: str) -> list[str]:
    """Every code in `text`, as issued, in order of first appearance."""
    found: list[str] = []
    for match in _LOOSE_RE.finditer(text):
        token = canonical_token(match.group(0))
        if token and token not in found:
            found.append(token)
    return found


def _broken(match: re.Match) -> bool:
    opened, category, code, closed = match.groups()
    if opened and closed:
        return len(code) != 6                       # a whole code is handled as a code
    if opened or closed:
        return True
    plain = code.translate(_READ_AS)
    return (len(code) == 6 and category.isupper() and all(ch in ALPHABET for ch in plain)
            and any(ch.isdigit() for ch in plain) and any(ch.isalpha() for ch in plain))


def restore_codes(text: str, value_of: Callable[[str], str | None]) -> tuple[str, int, list[str]]:
    """`text` with every code `value_of` knows replaced by its value: (text, codes replaced, pieces
    left as they are). Left and reported, as written: a code this vault does not hold, and what
    looks like a code but is not a whole one (a missing bracket or character). Nothing is guessed."""
    restored = 0
    left: list[str] = []
    spans: list[tuple[int, int]] = []

    def swap(match: re.Match) -> str:
        nonlocal restored
        written = match.group(0)
        token = canonical_token(written)
        value = value_of(token) if token else None
        if value is not None:
            restored += 1
            return value
        # Reported: a code as issued that this vault does not hold, or one of its categories in
        # another case. "[see-below1]" in an answer is not a code and is left alone.
        if (TOKEN_RE.fullmatch(written) or match.group(1).upper() in TOKENIZED_CATEGORIES) and written not in left:
            left.append(written)
        return written

    for match in _LOOSE_RE.finditer(text):
        spans.append(match.span())
    for match in _BROKEN_RE.finditer(text):
        if _broken(match) and not any(a < match.end() and match.start() < b for a, b in spans):
            piece = match.group(0).strip()
            if piece not in left:
                left.append(piece)
    return _LOOSE_RE.sub(swap, text), restored, left
