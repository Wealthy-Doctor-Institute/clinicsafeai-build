"""Name propagation and variant linking within one document (spec 9.2, 15).

Detectors find a full name where a label or title gives context ("Patient: Mary Johnson") and
often miss the same person later in the note ("Mary reports less pain", "Johnson, Mary"). This
module builds an index of the full names already found in a document, then:

- links a detected name variant to its full name (same category, same lookup value), so the
  vault issues one token per person and Restore names gives back the full name;
- finds further capitalized mentions of a known name part that no detector reported.

Rules that keep it safe:
- a part shared by two different full names is still replaced, but linked to neither;
- a doctor's name is never linked to a patient's or a relative's name, and the reverse;
- a part that is also a common English word ("May", "Will", "Faith") becomes a review item,
  never an automatic replacement;
- only mentions that start with a capital letter are propagated.

Nothing here derives a token from a value: linking only chooses which value the vault looks up
(invariant 5).
"""

from __future__ import annotations

import re
import unicodedata

NAME_TYPES = ("PATIENT", "DOCTOR", "PERSON")
_PRIORITY = {"PATIENT": 3, "DOCTOR": 2, "PERSON": 1}

_TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "mister", "doctor"}
_CREDENTIALS = {"md", "do", "np", "pa", "pa-c", "rn", "lpn", "aprn", "dnp", "phd", "facr", "facp",
                "dds", "dmd", "pharmd", "od", "dpm", "mph", "mba", "crnp", "fnp", "fnp-c", "pac"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_DROP = _TITLES | _CREDENTIALS | _SUFFIXES

# Name parts that are also ordinary words in clinical English. A capitalized mention of one of
# these may start a sentence ("May we call...", "Will follow up"), so it is only ever reviewed.
COMMON_WORDS = {
    "may", "june", "april", "august", "will", "bill", "mark", "grant", "rose", "hope", "faith",
    "joy", "grace", "dawn", "summer", "winter", "autumn", "april", "art", "gene", "guy", "ray",
    "rich", "sue", "pat", "van", "young", "long", "price", "rice", "king", "brown", "green",
    "white", "black", "gray", "grey", "hill", "wood", "stone", "banks", "bell", "hall", "lane",
    "case", "cook", "miles", "page", "penny", "holly", "ivy", "lily", "amber", "angel", "chase",
    "chance", "hunter", "major", "sage", "win", "early", "love", "man", "hale", "west", "north",
    "south", "east", "best", "good", "little", "small", "short", "strong", "wise", "may's",
    "frank", "ernest", "earnest", "harmony", "patience", "prudence", "constance", "mercy",
    "sky", "star", "storm", "river", "brook", "reed", "drew", "carol", "don", "bob", "jack",
    "sandy", "rusty", "dusty", "duke", "baker", "turner", "walker", "porter", "foster", "carter",
    "mason", "fisher", "hunter", "parker", "cole", "rod", "bud", "doc", "nurse", "patient",
    "care", "well", "said", "chief", "head", "back", "neck", "foot", "hand", "arm", "leg",
    "day", "night", "light", "field", "golden", "silver", "noble", "free", "march",
}

_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['’-](?=[^\W\d_]))*")


def name_key(value: str) -> tuple[str, ...]:
    """Lookup key for a person's name: given names first, surname last, casefolded, without
    titles, credentials, suffixes and initials. "Johnson, Mary A." and "Ms. Mary Johnson, MD"
    give ("mary", "johnson")."""
    text = unicodedata.normalize("NFC", value).replace("’", "'").strip()
    segments = [s.strip() for s in text.split(",")]
    segments = [s for s in segments
                if s and not all(w.casefold().strip(".") in _DROP for w in s.split())]
    if len(segments) == 2:                   # "Last, First Middle"
        segments = [segments[1], segments[0]]
    words = []
    for segment in segments:
        for w in _WORD.findall(segment):
            folded = w.casefold()
            if folded in _DROP or len(folded) == 1:
                continue
            words.append(folded)
    return tuple(words)


_KIN_BEFORE = re.compile(
    r"(?i)\b(?:wife|husband|spouse|daughter|son|mother|father|sister|brother|niece|nephew|aunt|uncle|partner|"
    r"fianc[eé]e?|caregiver|grand(?:son|daughter|mother|father)|guardian|step(?:son|daughter|mother|father)|"
    r"son-in-law|daughter-in-law|friend|neighbou?r)[ \t]*[,:]?[ \t]*$")


def relative_context(text: str, start: int) -> bool:
    """True when a name follows a kinship or caregiver word ("her daughter Alicia"): that person is
    a relative, never the patient, whatever a model labelled them."""
    return bool(_KIN_BEFORE.search(text[max(0, start - 40):start]))


_LABEL_BEFORE = re.compile(r"(?i)\b(?:patient|pt|mr|mrs|ms|miss|mx|dr|doctor|prof)\.?[ \t]*:?[ \t]*$")


def labelled_context(text: str | None, start: int | None) -> bool:
    """True when a word follows a title or the word "Patient" ("Patient Holly", "Ms. May"): a
    name part that is also a common word is then a name, not a sentence-initial word."""
    if text is None or start is None:
        return False
    return bool(_LABEL_BEFORE.search(text[max(0, start - 20):start]))


def promotable(value: str, text: str | None = None, start: int | None = None) -> bool:
    """A low-confidence name guess may become a replacement when it names a known person: it
    starts with a capital letter, and none of its words is also a common English word unless a
    title or "Patient" comes right before it."""
    key = name_key(value)
    if not key or not value.strip()[:1].isupper():
        return False
    return not any(k in COMMON_WORDS for k in key) or labelled_context(text, start)


def _compatible(mention: str, owner: str) -> bool:
    """A doctor is never linked to a patient or a relative. A bare mention typed PERSON may link
    to a doctor's full name ("Collins" after "Dr. Kimberly Collins")."""
    if mention == "DOCTOR":
        return owner == "DOCTOR"
    if owner == "DOCTOR":
        return mention == "PERSON"
    return True


class NameIndex:
    """Full names found in one document and the parts they are made of."""

    def __init__(self) -> None:
        self._category: dict[tuple[str, ...], str] = {}
        self._display: dict[tuple[str, ...], str] = {}
        self._parts: dict[str, set[tuple[str, ...]]] = {}

    def __bool__(self) -> bool:
        return bool(self._display)

    def add(self, category: str, value: str) -> None:
        """Index a full name (two or more words after dropping titles and initials)."""
        if category not in NAME_TYPES:
            return
        key = name_key(value)
        if len(key) < 2:
            return
        current = self._category.get(key)
        if current is None or _PRIORITY[category] > _PRIORITY[current]:
            self._category[key] = category
        self._display.setdefault(key, " ".join(value.replace(",", " ").split()) if "," not in value
                                 else _display_from_key(value))
        for part in key:
            if len(part) >= 2:
                self._parts.setdefault(part, set()).add(key)

    def owner(self, category: str, value: str) -> tuple[str, ...] | None:
        """The one full name this mention refers to, or None when unknown or ambiguous."""
        key = name_key(value)
        if not key:
            return None
        if key in self._display:
            candidates = {key}
        elif len(key) == 1:
            candidates = set(self._parts.get(key[0], ()))
        else:                                # "Mary Ann Johnson" vs "Mary Johnson"
            candidates = {k for k in self._display if k[0] == key[0] and k[-1] == key[-1]}
        candidates = {k for k in candidates if _compatible(category, self._category[k])}
        return next(iter(candidates)) if len(candidates) == 1 else None

    def resolve(self, key: tuple[str, ...]) -> tuple[str, str]:
        """(category, value to look up in the vault) for a full name."""
        return self._category[key], self._display[key]

    def mentions(self, text: str) -> list[tuple[int, int, bool]]:
        """Capitalized mentions of any known name part: (start, end, review_only). Adjacent
        mentions separated by a space or a comma ("Johnson, Mary") are joined into one."""
        hits: list[tuple[int, int, bool]] = []
        for part in sorted(self._parts, key=len, reverse=True):
            pattern = re.compile(r"(?<![\w'’-])" + re.escape(part) + r"(?![\w-])(?!['’](?!s\b)\w)", re.IGNORECASE)
            for m in pattern.finditer(text):
                if not text[m.start()].isupper():
                    continue
                if any(s < m.end() and m.start() < e for s, e, _ in hits):
                    continue
                hits.append((m.start(), m.end(), part in COMMON_WORDS and not labelled_context(text, m.start())))
        hits.sort()
        joined: list[tuple[int, int, bool]] = []
        for s, e, review in hits:
            if joined and re.fullmatch(r",? ", text[joined[-1][1]:s]):
                ps, _, preview = joined[-1]
                joined[-1] = (ps, e, preview and review)
                continue
            joined.append((s, e, review))
        return joined


def _display_from_key(value: str) -> str:
    """"Johnson, Mary" -> "Mary Johnson", keeping the original capitalization."""
    words = [w for w in _WORD.findall(value.replace("’", "'"))
             if w.casefold() not in _DROP and len(w) > 1]
    key = name_key(value)
    by_fold = {w.casefold(): w for w in words}
    return " ".join(by_fold.get(k, k) for k in key)
