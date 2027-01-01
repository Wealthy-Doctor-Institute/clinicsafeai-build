"""The clinic's word lists as the engine uses them (R2.6, D-47, D-53, D-56): words always replaced, words never
replaced on their own, and words remembered as shown from a review. Needs no model, so Settings can refuse an entry
while the models still load (D-58)."""

from __future__ import annotations

import re

from contracts import CATEGORIES

from .plain_text import normalize_text
from .remember import never_word_ok


class AlwaysWords:
    """
    The words a clinic always replaces, found by their first word, so a list of thousands (every
    remembered decision joins it, D-53) costs a cell no more than a short one (D-56).
    """

    def __init__(self, entries: list[tuple[str, str]] = ()) -> None:
        """
        Args:
            entries (list[tuple[str, str]]): Words with their type.

        Raises:
            ValueError: For an entry without a type or without text.
        """
        self.keys: set[str] = set()                      # as the vault holds them
        self.plain: set[str] = set()                     # as the detectors read them
        self._by_first: dict[str, list[tuple[re.Pattern, str, str]]] = {}
        for text, category in entries:
            own = " ".join(str(text).split()).lower()
            words = _plain_words(text)
            if category not in CATEGORIES or category == "WORDING" or not 2 <= len(words) <= 200 \
                    or not any(ch.isalnum() for ch in words):
                raise ValueError("an always-list entry needs a type and some text")
            body = r"\s+".join(re.escape(w) for w in words.split())
            pattern = re.compile(r"(?<![\w])" + body + r"(?![\w])", re.IGNORECASE)
            self.keys.add(own)
            self.plain.add(words.lower())
            self._by_first.setdefault(self._words(words)[0], []).append((pattern, category, own))

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"\w+", text.lower())

    def in_text(self, text: str) -> list[tuple[re.Pattern, str, str]]:
        """
        The entries whose first word is in a text.

        Args:
            text (str): A unit's plain text (deid/plain_text.py).

        Returns:
            list[tuple[re.Pattern, str, str]]: Pattern, type and the entry's own key of each.
        """
        if not self._by_first:
            return []
        return [entry for word in dict.fromkeys(self._words(text)) for entry in self._by_first.get(word, ())]


def _plain_words(text: str) -> str:
    """An entry as the detectors read a file, so "O’Brien" on a list is "O'Brien" in a file."""
    return " ".join(normalize_text(str(text))[0].split())


def usable_word_lists(always: list[tuple[str, str]], never: list[str],
                      asked: list[str] = ()) -> tuple[AlwaysWords, dict[str, str], dict[str, str]]:
    """The clinic's word lists as the engine uses them; see `ClinicPrivacyEngine.set_word_lists`. The words not to
    replace map to the key the vault holds them by. Needs no model, so an entry can be refused while the models
    still load (D-58). Raises ValueError."""
    words_replaced = AlwaysWords(always)
    kept: dict[str, str] = {}
    shown: dict[str, str] = {}
    for text, into in [(t, kept) for t in never] + [(t, shown) for t in asked]:
        words = _plain_words(text)
        if not never_word_ok(words):
            raise ValueError("a never-list entry must be a word or name, not a number, date or address")
        into.setdefault(words.lower(), " ".join(str(text).split()).lower())
    if {*kept.values(), *shown.values()} & words_replaced.keys:
        raise ValueError("a word cannot be on both lists")
    # "O’Brien" replaced and "O'Brien" shown were two words to earlier versions: replaced, for the two are one name.
    kept = {w: own for w, own in kept.items() if w not in words_replaced.plain}
    return words_replaced, kept, {w: own for w, own in shown.items() if w not in kept and w not in words_replaced.plain}
