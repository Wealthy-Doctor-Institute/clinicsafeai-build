"""Decisions remembered for later files (R2.6, D-53, contract 0.12.0).

Keep it hidden, remembered, replaces the value in every later file without a question. Show it as
written, remembered, leaves an ordinary word as written in later files where the check asks about
it, and nowhere else: a word the grammar or a label marks as a person is still replaced (D-49), and
a remembered word inside a detected name is replaced with the name. Names, numbers, addresses and
contact details are never remembered as shown.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .names import COMMON_WORDS, NAME_TYPES


@dataclass(frozen=True)
class RememberArgs:
    """
    What may be remembered as shown.

    Attributes:
        words (frozenset[str]): Name parts that are also ordinary words ("may", "grace", "will").
            A name type is remembered as shown only for one of these.
        plain_types (frozenset[str]): Other types whose values may be ordinary words, such as a
            department or a profession. Every other type is an address, a number or a contact.
        max_words (int): Longest value, in words.
        actions (tuple[str, ...]): How an entry acts: "replace" (with its type) or "keep".
    """
    words: frozenset[str] = frozenset(COMMON_WORDS)
    plain_types: frozenset[str] = frozenset({"ORGANIZATION", "PROFESSION", "STATE", "COUNTRY"})
    max_words: int = 3
    actions: tuple[str, ...] = ("replace", "keep")


ARGS = RememberArgs()


def never_word_ok(text: str) -> bool:
    """A word or name for the never-list: some letters, no more than three digits, and not an
    email, a web address or a date."""
    words = " ".join(str(text).split())
    if not 2 <= len(words) <= 200 or not any(ch.isalpha() for ch in words):
        return False
    if "@" in words or "://" in words or words.lower().startswith("www.") or sum(ch.isdigit() for ch in words) > 3:
        return False
    return not re.search(r"\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4}", words)


def ordinary_word(category: str, value: str, args: RememberArgs = ARGS) -> bool:
    """
    Whether "Show it as written" may be remembered for this item.

    Args:
        category (str): The item's type.
        value (str): The item's text.
        args (RememberArgs): What may be remembered.

    Returns:
        bool: True only for an ordinary word or short phrase without digits.
    """
    words = " ".join(str(value).split())
    if not never_word_ok(words) or any(ch.isdigit() for ch in words) or len(words.split()) > args.max_words:
        return False
    if category in NAME_TYPES:
        return len(words.split()) == 1 and words.lower() in args.words
    return category in args.plain_types


def replace_ok(category: str, value: str) -> bool:
    """
    Whether "Keep it hidden" may be remembered for this item.

    Args:
        category (str): The item's type; the reviewer's own wording is never remembered.
        value (str): The item's text.

    Returns:
        bool: True when the value can stand on the always-replace list.
    """
    words = " ".join(str(value).split())
    return category != "WORDING" and 2 <= len(words) <= 200 and any(ch.isalnum() for ch in words)
