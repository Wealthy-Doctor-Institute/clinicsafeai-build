"""Re-identification tokens (spec 9.1, 9.2; SEC-5; 45 CFR 164.514(c)(1)).

A token is `[<CATEGORY>-<6 chars>]` with characters drawn from Crockford Base32 by `secrets`.
It is never computed from the identifier: no hash, no HMAC, no encryption of the value. The same
identifier gets the same token only because the vault looks it up by its normalized value.
"""

from __future__ import annotations

import re
import secrets
import unicodedata

from contracts import TOKEN_PATTERN

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"        # Crockford Base32: no I, L, O, U
TOKEN_LENGTH = 6
TOKEN_RE = re.compile(TOKEN_PATTERN)

# Lookup keys ignore formatting: digits only for numbers that are written many ways; letters and
# digits for identifiers that may contain letters, so "XJ123" and "BCB123" stay distinct.
_DIGITS_ONLY = {"PHONE", "FAX", "SSN"}
_ALNUM_ONLY = {"MRN", "HEALTH_PLAN", "ACCOUNT", "LICENSE", "DEVICE", "VEHICLE", "ID", "IP"}


def new_token(category: str) -> str:
    return f"[{category}-{''.join(secrets.choice(ALPHABET) for _ in range(TOKEN_LENGTH))}]"


def normalize_value(category: str, value: str) -> str:
    """Lookup key for (category, value): NFC, casefold, collapsed whitespace, no surrounding
    punctuation; identifiers and phone numbers reduced to their significant characters."""
    text = unicodedata.normalize("NFC", value).casefold()
    if category in _DIGITS_ONLY and (digits := re.sub(r"\D", "", text)):
        return digits
    if category in _ALNUM_ONLY and (alnum := "".join(ch for ch in text if ch.isalnum())):
        return alnum
    text = " ".join(text.split())
    start, end = 0, len(text)
    while start < end and not text[start].isalnum():
        start += 1
    while end > start and not text[end - 1].isalnum():
        end -= 1
    return text[start:end]
