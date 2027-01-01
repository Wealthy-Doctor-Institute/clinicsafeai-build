"""Re-identification tokens (spec 9.1, 9.2; SEC-5; 45 CFR 164.514(c)(1)).

A token is `[<CATEGORY>-<6 chars>]` with characters drawn from Crockford Base32 by `secrets`.
It is never computed from the identifier: no hash, no HMAC, no encryption of the value. The same
identifier gets the same token only because the vault looks it up by its normalized value.
"""

from __future__ import annotations

import re
import secrets
import unicodedata

from collections.abc import Iterable, Mapping

from contracts import TOKEN_PATTERN

from ..names import NAME_TYPES, full_key

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"        # Crockford Base32: no I, L, O, U
TOKEN_LENGTH = 6
TOKEN_RE = re.compile(TOKEN_PATTERN)

# Lookup keys of numbers ignore the signs between their letters and digits, and nothing else.
_DIGITS_ONLY = {"PHONE", "FAX", "SSN"}
_NUMBERS = _DIGITS_ONLY | {"MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID", "IP"}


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
    """
    Lookup key of a value: two values have one key only when they are the same to whoever reads them (F-19).

    Case, spacing and the signs between the parts of a number are only how it was written. Its letters, its leading zeros
    and the dots of an IP address are part of it: "0012345" and "12345" can be the record numbers of two patients.

    Args:
        category (str): A tokenized type.
        value (str): The value as written.

    Returns:
        str: The key; "" for a value without a letter or digit.
    """
    text = unicodedata.normalize("NFC", value).casefold()
    if category in _NUMBERS:
        signs = ".:" if category == "IP" else ""
        text = "".join(ch for ch in text if ch.isalnum() or ch in signs)
    text = " ".join(text.split())
    start, end = 0, len(text)
    while start < end and not text[start].isalnum():
        start += 1
    while end > start and not text[end - 1].isalnum():
        end -= 1
    return text[start:end]


def earlier_key(category: str, value: str) -> str:
    """The key 1.7.1 and earlier stored for a value. It names other values too ("12345" for "0012345", the digits alone of
    "1-800-FLOWERS"), so whoever finds a code by it compares the value the code was given for."""
    key = normalize_value(category, value)
    if category not in _NUMBERS:
        return key
    key = "".join(ch for ch in key if ch.isalnum())
    if category in _DIGITS_ONLY:
        return re.sub(r"\D", "", key) or key
    if category == "MRN" and key.isdigit() and len(key.lstrip("0")) >= 4:
        return key.lstrip("0")
    return key


def reader_key(category: str, value: str) -> str:
    """What tells a value from another one for a reader: for a name its words, initials and generation in any order, without
    title and case (D-70), for anything else its lookup key."""
    if category in NAME_TYPES and (key := full_key(value)):
        return " ".join(key)
    return normalize_value(category, value)


def values_meant(issued: Mapping[str, str], files: Iterable[tuple[str, str, str | None, object]]) -> dict[str, str | None]:
    """
    What each code of a text stands for, as the file the text comes from writes it.

    One code has several spellings of one value, and in an older vault it can have several values. The other
    codes of the text say which file is meant: a file is out when another one holds all of its codes of this text and more.
    When the files that are left write different values, the text does not say which, and nothing is guessed (F-19).

    Args:
        issued (Mapping[str, str]): Each code of the text the vault holds, with the value it was given for.
        files (Iterable[tuple[str, str, str | None, object]]): Each file that holds one: (code, document id, the value as
            that file writes it or None where that is not known, when it did, in an order).

    Returns:
        dict[str, str | None]: Code -> value; None for a code that stands for more than one thing.
    """
    holds: dict[str, set[str]] = {}
    by_code: dict[str, list[tuple]] = {}
    counted: dict[str, tuple] = {}
    for token, doc_id, value, when in files:
        holds.setdefault(doc_id, set()).add(token)
        by_code.setdefault(token, []).append((doc_id, value, when))
        if value is not None:
            count, last = counted.get(doc_id, (0, when))
            counted[doc_id] = (count + 1, max(last, when))
    # Of several spellings, that of the file most of the codes come from, the latest on a tie (QA-021).
    source = max(counted, key=counted.get) if counted else None
    meant: dict[str, str | None] = {}
    for token, value in issued.items():
        fits = _files_meant(token[1:-1].rsplit("-", 1)[0], value, by_code.get(token, []), holds)
        spellings = [(doc_id == source, when, written) for doc_id, written, when in fits or () if written is not None]
        meant[token] = None if fits is None else max(spellings)[2] if spellings else value
    return meant


def _files_meant(category: str, issued: str, files: list[tuple], holds: Mapping[str, set[str]]) -> list[tuple] | None:
    """The files of one code that the text can come from, None when they write different values."""
    def values(among: list[tuple]) -> int:
        written = {issued if value is None else value for _, value, _ in among}
        return len(written) if len(written) < 2 else len({reader_key(category, v) for v in written})

    if values(files) < 2:
        return files
    held = {frozenset(holds[doc_id]) for doc_id, _, _ in files}
    largest = {codes for codes in held if not any(codes < other for other in held)}
    fits = [f for f in files if holds[f[0]] in largest]
    return fits if values(fits) < 2 else None
