"""Runs many patterns over a text, each only where it can match (NFR-002).

Most rules hold one of a few words ("her daughter", "MRN", "moved from"). A pattern with none of its words in the
text cannot match and is not run, and one that begins with them is tried only where they stand. The words are read
from the pattern itself, so a rule and its words cannot drift apart; a pattern whose words cannot be read is run
everywhere.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from re import _constants as code
from re import _parser

from .deadline import check

_ODD_CASES = re.compile("[İıſ\u212a\u03bc]")             # letters that match i, s, k and the micro sign without their case
_EDGE = "\x01"                                            # stands at every edge of a word, as \b does
_ENOUGH = 4                                              # letters after which a word is rare enough
_MOST = 160                                               # spellings of one part of a pattern
_WORD_START = re.compile(r"\b(?=\w)")
_START = 4                                                # letters a word is looked up by
_REPEATS = (code.MAX_REPEAT, code.MIN_REPEAT, code.POSSESSIVE_REPEAT)


def needed_words(pattern: str) -> frozenset[str] | None:
    """Words, in small letters and with the edges of words marked, of which every text the pattern matches holds at
    least one; None when it has none."""
    return _needed(_parser.parse(pattern))


def _needed(items: Iterable) -> frozenset[str] | None:
    """The best such set of a sequence: the one least often in a text by chance."""
    found: list[frozenset[str]] = []
    spelled = {""}
    for op, value in [*items, (None, None)]:
        more = _spellings(op, value)
        if more and len(spelled) * len(more) <= _MOST and (len(more) == 1 or min(map(len, spelled)) < _ENOUGH):
            spelled = {one + two for one in spelled for two in more}
            continue
        found.append(frozenset(map(_marked, spelled)))
        spelled = more or {""}
        if op is code.SUBPATTERN:
            found.append(_needed(value[-1]) or frozenset({""}))
        elif op is code.BRANCH:
            found.append(frozenset().union(*(_needed(branch) or {""} for branch in value[1])))
        elif op in _REPEATS and value[0] > 0:
            found.append(_needed(value[2]) or frozenset({""}))
        elif op is code.ASSERT:
            found.append(_needed(value[1]) or frozenset({""}))      # it looks at the text too
    best = min(found, key=lambda words: sum(0.15 ** len(word) for word in words))
    if not all(best):
        return None
    return frozenset(word for word in best if not any(other in word for other in best - {word}))      # "son" stands for "grandson"


def _spellings(op, value) -> set[str] | None:
    """Everything an item can be, whatever its case, when that is a few words: "D", "[Dd]", "(?:son|daughter)", "s?"."""
    if op is code.LITERAL:
        return {chr(value).lower()}
    if op is code.AT and value is code.AT_BOUNDARY:
        return {_EDGE}
    if op is code.IN and all(kind is code.LITERAL for kind, _ in value):
        return {chr(v).lower() for _, v in value}
    if op is code.SUBPATTERN:
        return _sequence(value[-1])
    if op is code.BRANCH:
        branches = [_sequence(branch) for branch in value[1]]
        return _few(set().union(*branches)) if all(branches) else None
    if op in _REPEATS and value[:2] == (0, 1):
        inner = _sequence(value[2])
        return inner and _few(inner | {""})
    return None


def _sequence(items: Iterable) -> set[str] | None:
    spelled = {""}
    for op, value in items:
        more = _spellings(op, value)
        spelled = more and _few({one + two for one in spelled for two in more})
        if not spelled:
            return None
    return spelled


def _few(words: set[str]) -> set[str] | None:
    return words if len(words) <= _MOST else None


def _marked(word: str) -> str:
    """A word with the edges inside it marked, and those at its ends where the pattern asks for them."""
    bare = word.replace(_EDGE, "")
    inside = _mark(bare).strip(_EDGE)
    return (_EDGE if word.startswith(_EDGE) and bare else "") + inside + (_EDGE if word.endswith(_EDGE) and bare else "")


def _mark(text: str) -> str:
    return re.sub(r"\b", _EDGE, text)


def first_words(pattern: str) -> frozenset[str] | None:
    """The first letters of the words that every match begins with, at the start of a word; None when a match can
    begin in another way."""
    openings, _ = _openings(_parser.parse(pattern))
    words = {word.replace(_EDGE, "")[:_START] for word in openings}
    return frozenset(words) if all(word[:1] == _EDGE for word in openings) and all(re.match(r"\w", word) for word in words) else None


def _openings(items: Iterable) -> tuple[set[str], bool]:
    """How every match of a sequence begins, cut after a few letters, and whether that is the whole of it."""
    openings = {""}
    for op, value in items:
        if op is code.SUBPATTERN:
            more, whole = _openings(value[-1])
        elif op is code.BRANCH:
            branches = [_openings(branch) for branch in value[1]]
            more, whole = set().union(*(b for b, _ in branches)), all(w for _, w in branches)
        elif op in _REPEATS and value[:2] == (0, 1):
            more, whole = _openings(value[2])
            more.add("")
        else:
            more, whole = _spellings(op, value), True
        if not more or not whole and "" in more:
            return openings, False
        openings = {(one + two)[:_START + 2] for one in openings for two in more}
        if not whole:
            return openings, False
        if all(len(word) > _START + 1 for word in openings):
            break                                        # what follows changes nothing
    return openings, True


class Rules:
    """A list of patterns, each run only where it can match."""

    def __init__(self, patterns: Iterable[str]) -> None:
        self.patterns = [re.compile(pattern) for pattern in patterns]
        self._needed = [needed_words(p.pattern) for p in self.patterns]
        self._first = [first_words(p.pattern) for p in self.patterns]
        self._by_start: dict[str, list[str]] = {}
        for word in frozenset().union(*(words for words in self._needed if words)):
            self._by_start.setdefault(word[:_START], []).append(word)
        self._short = [start for start in self._by_start if len(start) < _START]

    def matches(self, text: str) -> Iterator[tuple[int, re.Match]]:
        """(number of the pattern, match) of every match, as `finditer` gives them pattern by pattern."""
        if _ODD_CASES.search(text):
            for number, pattern in enumerate(self.patterns):
                check()
                yield from ((number, m) for m in pattern.finditer(text))
            return
        low = text.lower()
        marked = _mark(low)
        starts = {marked[i:i + _START] for i in range(len(marked))} & self._by_start.keys()
        present = {word for start in (*starts, *self._short) for word in self._by_start[start] if word in marked}
        places: dict[str, list[int]] = {}
        for m in _WORD_START.finditer(text):
            for size in range(1, _START + 1):
                places.setdefault(low[m.start():m.start() + size], []).append(m.start())
        for number, (pattern, needed, first) in enumerate(zip(self.patterns, self._needed, self._first, strict=True)):
            if needed is not None and needed.isdisjoint(present):
                continue
            check()
            if first is None:
                yield from ((number, m) for m in pattern.finditer(text))
                continue
            end = 0
            for place in sorted({place for word in first & places.keys() for place in places[word]}):
                if place >= end and (m := pattern.match(text, place)):
                    end = m.end()
                    yield number, m
