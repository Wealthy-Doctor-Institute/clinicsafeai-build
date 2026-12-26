"""The clinic's word lists as the engine uses them (R2.6, D-47, D-53, D-56): words always replaced, words never
replaced on their own, and words remembered as shown from a review. Needs no model, so Settings can refuse an entry
while the models still load (D-58)."""

from __future__ import annotations

import re

from contracts import CATEGORIES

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
        self.keys: set[str] = set()
        self._by_first: dict[str, list[tuple[re.Pattern, str, str]]] = {}
        for text, category in entries:
            words = " ".join(str(text).split())
            if category not in CATEGORIES or category == "WORDING" or not 2 <= len(words) <= 200 \
                    or not any(ch.isalnum() for ch in words):
                raise ValueError("an always-list entry needs a type and some text")
            body = r"\s+".join(re.escape(w) for w in words.split())
            pattern = re.compile(r"(?<![\w])" + body + r"(?![\w])", re.IGNORECASE)
            self.keys.add(words.lower())
            self._by_first.setdefault(self._words(words)[0], []).append((pattern, category, words.lower()))

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"\w+", text.lower())

    def in_text(self, text: str) -> list[tuple[re.Pattern, str, str]]:
        """
        The entries whose first word is in a text.

        Args:
            text (str): A unit's text.

        Returns:
            list[tuple[re.Pattern, str, str]]: Pattern, type and lower-case text of each.
        """
        if not self._by_first:
            return []
        return [entry for word in dict.fromkeys(self._words(text)) for entry in self._by_first.get(word, ())]


def usable_word_lists(always: list[tuple[str, str]], never: list[str], asked: list[str] = ()) -> tuple[AlwaysWords, frozenset, frozenset]:
    """The clinic's word lists as the engine uses them; see `ClinicPrivacyEngine.set_word_lists`. Needs no
    model, so an entry can be refused while the models still load (D-58). Raises ValueError."""
    words_replaced = AlwaysWords(always)
    kept, shown = set(), set()
    for words, into in [(t, kept) for t in never] + [(t, shown) for t in asked]:
        words = " ".join(str(words).split())
        if not never_word_ok(words):
            raise ValueError("a never-list entry must be a word or name, not a number, date or address")
        into.add(words.lower())
    if (kept | shown) & words_replaced.keys:
        raise ValueError("a word cannot be on both lists")
    return words_replaced, frozenset(kept), frozenset(shown - kept)
