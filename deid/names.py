"""Name propagation and variant linking within one document (spec 9.2, 15).

Detectors find a full name where a label or title gives context ("Patient: Mary Johnson") and
often miss the same person later in the note ("Mary reports less pain", "Johnson, Mary"). This
module builds an index of the full names already found in a document, then:

- links a detected name variant to its full name (same category, same lookup value), so the
  vault issues one token per person and Restore names gives back the full name;
- finds further capitalized mentions of a known name part that no detector reported.

Rules that keep it safe:
- a part shared by two different full names is still replaced, but linked to neither;
- an initial, a generation or a middle name that two names do not share keeps them apart, and two
  names that each fill a cell of a table are two people (D-70): two codes for one person is a
  nuisance, one code for two people is a wrong name in a chart;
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
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from .context import person_context, word_use

NAME_TYPES = ("PATIENT", "DOCTOR", "PERSON")
_PRIORITY = {"PATIENT": 3, "DOCTOR": 2, "PERSON": 1}

_TITLES = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir", "madam", "mister", "doctor",
           # forms of address in Spanish, French, German and Italian
           "señor", "señora", "señorita", "sra", "srta", "don", "doña", "monsieur", "madame", "mademoiselle",
           "mme", "mlle", "herr", "frau", "signor", "signora", "signorina", "senhor", "senhora"}
_CREDENTIALS = {"md", "do", "np", "pa", "pa-c", "rn", "lpn", "aprn", "dnp", "phd", "facr", "facp",
                "dds", "dmd", "pharmd", "od", "dpm", "mph", "mba", "crnp", "fnp", "fnp-c", "pac"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}
_DROP = _TITLES | _CREDENTIALS | _SUFFIXES
_NAMED_LIKE_A_TITLE = {"don", "herr"}                                 # "Don Smith", "Michael Herr"
_GENERATION_NAME = {"junior": "jr", "senior": "sr"}
# Degrees written with full stops after a name: "Sarah Lee, M.D.". Their letters are nobody's initials.
_DOTTED_DEGREE = re.compile(r"(?i)(?<=[^\W\d_]{2})(\.?[\s,]+)(?:ph\.\s?d|pharm\.\s?d|m\.\s?d|d\.\s?o|r\.\s?n|n\.\s?p|p\.\s?a|"
                            r"m\.\s?p\.\s?h|d\.\s?p\.\s?m|d\.\s?d\.\s?s|d\.\s?n\.\s?p)\.?(?=\s*(?:,|$))")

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


@dataclass(frozen=True)
class NameParts:
    """
    A person's name taken apart, given names first.

    Args:
        words (tuple[str, ...]): Its full words, casefolded: ("john", "smith").
        initials (tuple[str, ...]): Its single letters, casefolded: ("a",).
        generation (str): "jr", "sr", "ii", "iii", "iv", "v" or "".
        written (tuple[str, ...]): Words and initials as written, surname last: ("John", "A.", "Smith").
    """
    words: tuple[str, ...] = ()
    initials: tuple[str, ...] = ()
    generation: str = ""
    written: tuple[str, ...] = ()


def _degree(segment: list[str], at: int, first: bool, name: list[str]) -> bool:
    """
    Whether a word that can be a degree is one here, and not a name ("Kim Do", "Md Rahman", "Pa Houa Vang").

    Args:
        segment (list[str]): The words between two commas.
        at (int): The place of the word in it.
        first (bool): True for the words before the first comma.
        name (list[str]): Every word of the whole name.

    Returns:
        bool: True for "Sarah Lee DO" and "Lee, Sarah MD", False for "Kim Do Nguyen" and "Do, Kim".
    """
    word, last = segment[at], at == len(segment) - 1
    folded = word.casefold()
    if folded not in ("do", "md", "pa"):
        return True
    others = [w for w in name if len(w) > 1 and w is not word and w.casefold() not in _DROP - _NAMED_LIKE_A_TITLE]
    if not last:                                                 # a name goes on after it: "DO Jane Smith" only
        return at == 0 and word.isupper() and not segment[1].isupper()
    doctor = any(w.casefold() in ("dr", "doctor") for w in name)
    if folded != "do":                                           # "Vang, Pa" is a name, "Lee, PA" and "Sarah Lee, Md" are not
        return not (len(segment) == 1 and not first and word.istitle() and len(others) == 1 and not doctor)
    if len(segment) == 1 and first:                              # "Do, Kim"
        return not any(len(w) > 1 and w is not word and w.casefold() not in _TITLES - _NAMED_LIKE_A_TITLE for w in name)
    if len(segment) == 1:                                        # "Sarah Lee, DO"
        return True
    if word.isupper() and not all(w.isupper() for w in others):  # "Sarah Lee DO"
        return True
    return word != "Do" and (len(others) >= 2 or doctor)         # "SARAH LEE DO" is a degree, "KIM DO" a name


def _title(segment: list[str], at: int, first: bool) -> bool:
    """Whether a word that can be a title is one here: "Don" is a name in "Don Smith" and "Smith, Don", "Herr" in
    "Michael Herr"."""
    folded = segment[at].casefold()
    if folded == "herr":
        return at == 0 and first and len(segment) > 1
    if folded == "don":
        following = [w for w in segment[at + 1:] if len(w) > 1]
        return at == 0 and first and (len(following) >= 2 or segment[at] == "don" and bool(following))
    return True


def name_parts(value: str) -> NameParts:
    """
    Takes a name apart: titles and degrees go, initials and the generation are kept apart from the words.

    Args:
        value (str): A name as written: "Smith, John A.", "Dr. Kim Do Nguyen", "Hale Jr., Robert".

    Returns:
        NameParts: Its parts, empty when nothing in it is a name.
    """
    text = unicodedata.normalize("NFC", value).replace("’", "'").strip()
    while (shorter := _DOTTED_DEGREE.sub(r"\1", text).rstrip(" ,")) != text and shorter:
        text = shorter
    segments = [[(m.group(), text_[m.end():m.end() + 1] == ".") for m in _WORD.finditer(text_)] for text_ in text.split(",")]
    segments = [s for s in segments if s]
    everyone = [w for s in segments for w, _ in s]
    generation_, read = "", []
    for n, segment in enumerate(segments):
        before = sum(len(w) > 1 and w.casefold() not in _DROP for s in read for w, _ in s)
        while segment:                                           # what follows a name: a degree, a generation
            words = [w for w, _ in segment]
            last, own = words[-1].casefold(), sum(len(w) > 1 and w.casefold() not in _TITLES - _NAMED_LIKE_A_TITLE for w in words[:-1])
            if last in _CREDENTIALS and _degree(words, len(words) - 1, n == 0, everyone):
                segment = segment[:-1]
            elif (last in _SUFFIXES and last != "v" and own + before + (len(words) == 1 and n)
                  or last == "v" and not segment[-1][1] and (own >= 2 and not before or len(words) == 1 and before >= 2)
                  or last in _GENERATION_NAME and (own >= 2 or len(words) == 1 and before)):
                generation_, segment = generation_ or _GENERATION_NAME.get(last, last), segment[:-1]
            else:
                break
        words = [w for w, _ in segment]
        kept = [(w, dot) for at, (w, dot) in enumerate(segment)
                if not (w.casefold() in _TITLES and _title(words, at, n == 0)
                        or w.casefold() in _CREDENTIALS and _degree(words, at, n == 0, everyone)
                        or w.casefold() in _SUFFIXES and w.casefold() != "v")]
        if kept and n >= 2 and read and all(len(w) == 1 for w, _ in kept):
            read[-1] = read[-1] + kept                           # "Smith, John, A."
        elif kept:
            read.append(kept)
    if len(read) == 2:                                           # "Last, First Middle"
        read = [read[1], read[0]]
    tokens = [token for segment in read for token in segment]
    return NameParts(tuple(w.casefold() for w, _ in tokens if len(w) > 1), tuple(w.casefold() for w, _ in tokens if len(w) == 1),
                     generation_, tuple(w + "." * (dot and len(w) == 1) for w, dot in tokens))


def name_key(value: str) -> tuple[str, ...]:
    """The full words of a person's name: given names first, surname last, casefolded, without
    titles, credentials, suffixes and initials. "Johnson, Mary A." and "Ms. Mary Johnson, MD"
    give ("mary", "johnson"). Two people can share it: `full_key` tells them apart."""
    return name_parts(value).words


def full_key(value: str) -> tuple[str, ...]:
    """
    What tells one person's name from another's (D-70), without accents and case.

    Args:
        value (str): A name as written.

    Returns:
        tuple[str, ...]: Its words, then "^a" for each initial and "~jr" for a generation: ("john", "smith", "^a").
            Empty for a text without a full word.
    """
    parts = name_parts(value)
    if not parts.words:
        return ()
    return (*map(fold, parts.words), *("^" + fold(i) for i in parts.initials), *(["~" + parts.generation] if parts.generation else ()))


_KIN_BEFORE = re.compile(
    r"(?i)\b(?:wife|husband|spouse|daughter|son|mother|father|sister|brother|niece|nephew|aunt|uncle|partner|"
    r"fianc[eé]e?|caregiver|carer|grand(?:son|daughter|mother|father|child)|guardian|step(?:son|daughter|mother|father)|"
    r"(?:son|daughter|mother|father|sister|brother)-in-law|cousin|friend|neighbou?r|lodger|roommate|housemate|"
    r"emergency contact|next of kin|"
    # the same words in Spanish, French, German and Italian
    r"hij[oa]|espos[oa]|marido|mujer|madre|padre|herman[oa]|abuel[oa]|ti[oa]|sobrin[oa]|prim[oa]|"
    r"fils|fille|mari|femme|[ée]pou(?:x|se)|m[èe]re|p[èe]re|fr[èe]re|s[oœ]ur|"
    r"sohn|tochter|ehemann|ehefrau|mutter|vater|bruder|schwester|"
    r"figli[oa]|marito|moglie|fratello|sorella)[ \t]*[,:]?[ \t]*$")


def relative_context(text: str, start: int) -> bool:
    """True when a name follows a kinship or caregiver word ("her daughter Alicia"): that person is
    a relative, never the patient, whatever a model labelled them."""
    return bool(_KIN_BEFORE.search(text[max(0, start - 40):start]))


_LABEL_BEFORE = re.compile(r"(?i)\b(?:patient|paciente|patiente?|patientin|pt|mr|mrs|ms|miss|mx|dr|doctor|prof)\.?[ \t]*:?[ \t]*$")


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


def written_like_a_name(value: str) -> bool:
    """A lower-case mention that is a whole name ("grace liu", "g. liu", "liu, grace"), not one word."""
    words = [w.strip(".") for w in re.split(r"[\s,]+", value.strip()) if w.strip(".")]
    return len(name_key(value)) >= 2 or (len(words) >= 2 and len(name_key(value)) == 1 and any(len(w) == 1 for w in words))


def _compatible(mention: str, owner: str) -> bool:
    """A doctor is never linked to a patient or a relative. A bare mention typed PERSON may link
    to a doctor's full name ("Collins" after "Dr. Kimberly Collins")."""
    if mention == "DOCTOR":
        return owner == "DOCTOR"
    if owner == "DOCTOR":
        return mention == "PERSON"
    return True


# -- matching keys -----------------------------------------------------------------------------------
PARTICLES = frozenset({"de", "la", "del", "della", "der", "den", "van", "von", "da", "di", "du", "le", "dos",
                       "das", "do", "ter", "ten", "zu", "af", "bin", "ibn", "al", "el", "y", "e", "ó", "o"})
# Dotted or capital initials that are everyday clinical abbreviations: replaced as a person's
# initials only next to a word such as "initialled" (QA-007, QA-011).
_CLINICAL_INITIALS = frozenset({
    "po", "iv", "im", "sc", "sq", "sl", "pr", "bid", "tid", "qid", "qd", "qhs", "qam", "qpm", "prn", "npo",
    "od", "os", "ou", "am", "pm", "bp", "hr", "rr", "pt", "ot", "er", "ed", "or", "us", "ct", "mr", "dr",
    "md", "do", "np", "pa", "rn", "id", "dc", "ad", "as", "au", "gi", "gu", "ms", "ra", "oa", "mg", "dm",
    "htn", "cad", "chf", "uti", "na", "nad", "wnl", "hpi", "ros", "pmh", "ie", "eg", "vs", "ac", "pc", "hs",
    "tb", "hx", "dx", "tx", "rx", "sx", "fx", "bm", "bs", "cv", "ms", "ent", "icu", "ekg", "ecg", "mri",
})
_INITIALS = re.compile(r"(?:[A-Z]\.){2,4}|[A-Z]{2,4}")
_INITIALS_CUE = re.compile(r"(?i)\b(?:initial(?:l?ed|s)?|signed(?: by)?|signature)\b[^\n]{0,40}$")
_ALIAS_CUE = re.compile(
    r"(?i)\b(?:prefers? to be called|likes? to be called|goes by|known as|also known as|a\.?k\.?a\.?|alias|"
    r"nick-?names?(?: used by \w+)?|call(?:s|ed)? (?:her|him|them|me)|(?:is|was) called)\b[^.\n]{0,40}$")


def generation(value: str) -> str:
    """ "jr", "sr", "ii", "iii", "iv", "v" or "" for a name as written. It tells two people apart ("Robert Hale Jr." and
    his father "Robert Hale Sr.")."""
    return name_parts(value).generation


def fold(word: str) -> str:
    """Casefolded word without accents, so "José" and "JOSE" compare equal."""
    decomposed = unicodedata.normalize("NFKD", word.replace("ß", "ss").replace("ẞ", "SS"))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).casefold()


@lru_cache(maxsize=65_536)
def _translit(word: str) -> str:
    """A second, looser form for names typed without umlauts: "Mueller" and "Müller" -> "muller"."""
    return fold(word).replace("ae", "a").replace("oe", "o").replace("ue", "u")


def _fold_text(text: str) -> str:
    """`text` with every character folded to one base character (same length, same offsets)."""
    out = []
    for ch in text:
        base = unicodedata.normalize("NFKD", ch)
        base = "".join(c for c in base if not unicodedata.combining(c)) or ch
        out.append(base[0].casefold() if len(base[0].casefold()) == 1 else base[0])
    return "".join(out)


@lru_cache(maxsize=262_144)
def _edits(a: str, b: str) -> int:
    """Edit distance where swapping two neighbouring letters counts once; 3 means "3 or more"."""
    if a == b:
        return 0
    if abs(len(a) - len(b)) > 2:
        return 3
    prev2, prev = None, list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            best = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + cost)
            if prev2 is not None and i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                best = min(best, prev2[j - 2] + 1)
            cur.append(best)
        prev2, prev = prev, cur
    return min(prev[-1], 3)


def _misspelt(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    """Two full names that differ by a typing slip: the first name is the same or has two letters
    swapped, the surname differs by at most one letter, and everything between is equal. "Mario" for
    "Maria" is another person, not a slip."""
    if len(a) != len(b) or len(a) < 2 or a == b or a[1:-1] != b[1:-1] or min(len(a[-1]), len(b[-1])) < 4:
        return False
    first, last = _edits(a[0], b[0]), _edits(a[-1], b[-1])
    swapped = first == 1 and sorted(a[0]) == sorted(b[0])
    return (first == 0 or swapped) and last <= 1


def _slip_key(base: tuple[str, ...]) -> tuple:
    """The same for any two names `_misspelt` can call one: as many words, the same words between the
    first and the last, and a first name of the same letters in some order."""
    return len(base), "".join(sorted(base[0])), base[1:-1]


def _alike(one: str, other: str) -> bool:
    """Whether two parts of a name can be the same: "a" and "adam", "ann" and "anne", never "a" and "b"."""
    if len(one) == 1 or len(other) == 1:
        return one[0] == other[0]
    return _translit(one) == _translit(other) or _edits(one, other) <= 1


def _pieces(words) -> list[str]:
    return [_translit(piece) for word in words for piece in {word, *word.split("-")}]


def _all_in(few: list[str], many: list[str]) -> bool:
    left = list(many)
    for part in few:
        found = next((p for p in left if _alike(part, p)), None)
        if found is None:
            return False
        left.remove(found)
    return True


def initials_of(value: str) -> str:
    """ "mg" for "M.G." or "MG"; "" when the text is not written as initials."""
    v = value.strip().strip("\"“”'‘’()")
    return v.replace(".", "").lower() if _INITIALS.fullmatch(v) else ""


def initials_context(text: str | None, start: int | None) -> bool:
    return bool(text is not None and start is not None and _INITIALS_CUE.search(text[max(0, start - 60):start]))


def alias_context(text: str | None, start: int | None) -> bool:
    """True right after "prefers to be called", "nickname:", "staff call her": the name that follows is
    another name for the patient."""
    return bool(text is not None and start is not None and _ALIAS_CUE.search(text[max(0, start - 70):start]))


class _Spelling:
    """Where the full names of an index are, by the ways a mention can be written (D-58). Every name
    was compared with every other before: a list of 3,000 names took minutes."""

    def __init__(self, spell: Callable[[str], str]) -> None:
        self.spell = spell                                     # how letters are compared: as they are, or without umlauts
        self.whole: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
        self.outer: dict[tuple[str, str], set[tuple[str, ...]]] = {}        # first and last word
        self.starts: dict[tuple[str, ...], set[tuple[str, ...]]] = {}       # its first words, one or more, not all
        self.ends: dict[tuple[str, ...], set[tuple[str, ...]]] = {}
        self.parts: dict[str, set[tuple[str, ...]]] = {}

    def words(self, base: tuple[str, ...]) -> tuple[str, ...]:
        return tuple(map(self.spell, base))

    def add(self, key: tuple[str, ...], base: tuple[str, ...]) -> None:
        words = self.words(base)
        self.whole.setdefault(words, set()).add(key)
        self.outer.setdefault((words[0], words[-1]), set()).add(key)
        for n in range(1, len(words)):
            self.starts.setdefault(words[:n], set()).add(key)
            self.ends.setdefault(words[-n:], set()).add(key)


class NameIndex:
    """Full names found in one document and the parts they are made of. Names are compared without
    accents and case; an initial and a generational suffix keep two people apart (`full_key`)."""

    def __init__(self) -> None:
        # Each role a full name has in this document (D-54): one person can be the patient in one
        # column and the physician in another, and each role is linked on its own.
        self._roles: dict[tuple[str, ...], set[str]] = {}
        self._display: dict[tuple[str, ...], str] = {}
        self._parts: dict[str, set[tuple[str, ...]]] = {}
        self._alias: dict[tuple[str, ...], tuple[str, ...]] = {}
        self._exact, self._loose = _Spelling(str), _Spelling(_translit)
        self._slips: dict[tuple, set[tuple[str, ...]]] = {}      # names a misspelling can stand for, see _slip_key
        self._initials: dict[str, set[tuple[str, ...]]] = {}
        self._short: dict[str, set[tuple[str, ...]]] = {}        # given name cut after three letters or more
        self._compiled: list[tuple[str, re.Pattern]] | None = None     # made by _part_patterns()
        self._listed: set[tuple[str, ...]] = set()               # names that fill a cell of a table

    def _same_person(self, key: tuple[str, ...], listed: bool = False) -> tuple[str, ...] | None:
        """An indexed name that `key` is another spelling of: the same letters without umlauts
        ("Mueller"), the given names alone ("Mary Ann" for "Mary Ann Whitfield"), or a misspelling
        with the first name intact ("Maira Gonzales"). Never one without an initial that `key` has,
        and never the name in one cell of a list for the name in another ("Anna Hansen", "Anna Hanson")."""
        base, gen = self._base(key), self._generation(key)
        if len(base) == 2 and base[0] == "don" and not listed:                  # "Don Carlos", after "Carlos Ruiz"
            called = {k for k in self._parts.get(base[1], ()) if self._base(k)[0] == base[1]}
            if len(called) == 1:
                return next(iter(called))
        found = set()
        none: set[tuple[str, ...]] = set()
        for k in (self._loose.whole.get(self._loose.words(base), none) | self._exact.starts.get(base, none)
                  | self._slips.get(_slip_key(base), none)):
            b = self._base(k)
            if b == base or listed and k in self._listed:
                continue
            if gen and self._generation(k) not in ("", gen) or Counter(self._letters(key)) - Counter(self._letters(k)):
                continue
            if tuple(map(_translit, b)) == tuple(map(_translit, base)) or (len(b) > len(base) and b[:len(base)] == base) \
                    or _misspelt(b, base):
                found.add(k)
        found = {self._fullest(k) for k in found}
        return next(iter(found)) if len(found) == 1 else None

    def __bool__(self) -> bool:
        return bool(self._display)

    # -- keys -----------------------------------------------------------------------------------
    _key = staticmethod(full_key)

    @staticmethod
    def _base(key: tuple[str, ...]) -> tuple[str, ...]:
        end = len(key)
        while end and key[end - 1][0] in "^~":
            end -= 1
        return key[:end]

    @staticmethod
    def _letters(key: tuple[str, ...]) -> list[str]:
        """The initials of a key: ["a"] for "John A. Smith"."""
        return [part[1:] for part in key if part[0] == "^"]

    @staticmethod
    def _generation(key: tuple[str, ...]) -> str:
        return key[-1][1:] if key and key[-1].startswith("~") else ""

    def add(self, category: str, value: str, listed: bool = False) -> None:
        """
        Index a full name (two or more words after dropping titles and initials).

        Args:
            category (str): Its type; anything but a name is left out.
            value (str): The name as written.
            listed (bool): True for a name that fills a cell of a table. Two different names in a list are
                two people, however alike they are written (D-70).
        """
        if category not in NAME_TYPES:
            return
        key = self._key(value)
        base = self._base(key)
        if len(base) < 2:
            return
        if key not in self._display and (same := self._same_person(key, listed)) is not None:
            self._alias[key] = same                # another spelling of a name already indexed
            key, base = same, base + self._base(same)
        if listed:
            self._listed.add(key)
        self._roles.setdefault(key, set()).add(category)
        self._compiled = None
        if key not in self._display:
            self._display[key] = (" ".join(value.replace(",", " ").split()) if "," not in value
                                  else _in_order(value))
            self._place(key)
        for part in base:
            for piece in {part, *part.split("-")}:
                if len(piece) >= 2:
                    self._parts.setdefault(piece, set()).add(key)
                    for spelling in (self._exact, self._loose):
                        spelling.parts.setdefault(spelling.spell(piece), set()).add(key)

    def _place(self, key: tuple[str, ...]) -> None:
        """Notes a new full name under every way a mention of it is looked up."""
        base = self._base(key)
        self._exact.add(key, base)
        self._loose.add(key, base)
        self._slips.setdefault(_slip_key(base), set()).add(key)
        for n in range(3, len(base[0])):
            self._short.setdefault(base[0][:n], set()).add(key)
        letters = [w[0] for w in base if w not in PARTICLES] or [w[0] for w in base]      # "Van Le", "Al De": particles only
        forms = {"".join(letters), letters[0] + letters[-1]} | ({letters[0] + "*" + letters[-1]} if len(letters) == 2 else set())
        for form in forms:
            self._initials.setdefault(form, set()).add(key)

    def patients(self) -> set[tuple[str, ...]]:
        return {self._fullest(k, "PATIENT") for k, roles in self._roles.items() if "PATIENT" in roles}

    def category_of(self, key: tuple[str, ...]) -> str:
        """The highest role a full name has in this document."""
        return max(self._roles[key], key=_PRIORITY.__getitem__)

    # -- one person written with and without an initial (D-70) ---------------------------------------
    def _plays(self, key: tuple[str, ...], category: str | None) -> bool:
        return category is None or any(_compatible(category, role) for role in self._roles[key])

    def _fullest(self, key: tuple[str, ...], category: str | None = None) -> tuple[str, ...]:
        """
        The fuller form of a name that this document gives only one of: "John A. Smith" for "John Smith".

        Args:
            key (tuple[str, ...]): A full name of the index.
            category (str | None): The type of the mention it is looked up for; a doctor's fuller name says
                nothing about a patient.

        Returns:
            tuple[str, ...]: That form; `key` itself when there is none, when there are two ("John A. Smith" and
                "John B. Smith"), or when both are names of a list.
        """
        same = self._loose.whole.get(self._loose.words(self._base(key)), ())
        if len(same) < 2:
            return key
        mine, gen, listed = Counter(self._letters(key)), self._generation(key), key in self._listed
        more = {k: letters for k in same if self._generation(k) == gen and self._plays(k, category) and not (listed and k in self._listed)
                and mine < (letters := Counter(self._letters(k)))}
        most = [k for k, letters in more.items() if not any(letters < others for others in more.values())]
        return most[0] if len(most) == 1 else key

    def _another(self, key: tuple[str, ...], known: tuple[str, ...]) -> bool:
        """Whether an initial or a middle name says that a mention is not this person: "John B. Smith" is neither
        "John A. Smith" nor "John Adam Smith". What only one of them has says nothing."""
        a, b, mine, theirs = self._base(key), self._base(known), self._letters(key), self._letters(known)
        if not mine and (len(a) == 1 or not theirs and len(a) <= 2):
            return False
        if len(a) >= 2 and len(b) >= 2 and (_translit(a[0]) == _translit(b[0]) and _translit(a[-1]) == _translit(b[-1]) or _misspelt(a, b)):
            a, b = a[1:-1], b[1:-1]
        else:
            shared = set(_pieces(a)) & set(_pieces(b))           # "Müller" of "Müller-Lüdenscheidt" too
            a, b = ([w for w in words if shared.isdisjoint(_pieces([w]))] for words in (a, b))
        a, b = [*a, *mine], [*b, *theirs]
        return not _all_in(*sorted((a, b), key=len))

    def _meant(self, key: tuple[str, ...], pool, category: str | None) -> set[tuple[str, ...]]:
        """The people of `pool` a mention can mean, each once: a name with and without its initial is one person."""
        pool = {k for k in pool if self._plays(k, category) and not self._another(key, k)}
        if len(pool) < 2 and key not in pool:
            return {self._fullest(k, category) for k in pool}
        whole = self._fullest(key, category) if key in self._display else None
        pool = {self._fullest(k, category) for k in pool}
        return {whole} if whole in pool else pool                # written exactly like one of them

    # -- who a mention refers to -------------------------------------------------------------------
    def _by_initials(self, value: str, category: str | None) -> set[tuple[str, ...]]:
        letters = initials_of(value)
        if not letters:
            return set()
        pool = set(self._initials.get(letters, ()))
        if len(letters) == 3:
            pool |= {k for k in self._initials.get(letters[0] + "*" + letters[-1], ()) if letters[1] in (self._letters(k) or letters[1])}
        return {self._fullest(k, category) for k in pool if self._plays(k, category)}

    def _candidates(self, value: str, category: str | None = None) -> set[tuple[str, ...]]:
        return self._by_name(value, category) or self._by_initials(value, category)

    def _by_name(self, value: str, category: str | None = None) -> set[tuple[str, ...]]:
        key = self._key(value)
        if (alias := self._alias.get(key)) is not None:
            alike = {k for k in self._exact.whole[self._base(alias)] if self._generation(k) == self._generation(alias)}
            return self._meant(key, alike, category)
        base, gen, lead = self._base(key), self._generation(key), self._letters(key)
        if not base:
            return set()

        none: set[tuple[str, ...]] = set()
        for spelling in (self._exact, self._loose):
            mine = spelling.words(base)
            pool = spelling.whole.get(mine, none)
            if gen:
                pool = {k for k in pool if self._generation(k) in ("", gen)}
                exact = {k for k in pool if self._generation(k) == gen}
                pool = exact or pool
            if pool := self._meant(key, pool, category):
                return pool
            if len(base) == 1:
                pool = spelling.parts.get(mine[0], none)
                if lead:
                    pool = {k for k in pool if self._base(k)[0][:1] == lead[0]}
            else:                                            # then "Mary Ann", then "Ann Whitfield"
                pool = spelling.outer.get((mine[0], mine[-1])) or spelling.starts.get(mine) or spelling.ends.get(mine, none)
            if pool := self._meant(key, pool, category):
                return pool
        if len(base) == 1 and len(base[0]) >= 3:            # a short form of a given name: "Mari" for "Maria"
            if pool := self._meant(key, self._short.get(base[0], none), category):
                return pool
        if len(base) >= 2:                                   # a misspelling: "Maira Gonzales" for "Maria Gonzalez"
            return self._meant(key, {k for k in self._slips.get(_slip_key(base), none)
                                     if _misspelt(self._base(k), base) and (not gen or self._generation(k) in ("", gen))}, category)
        return set()

    def owners_of_parts(self, value: str) -> set[tuple[str, ...]]:
        """The full names that hold every word of `value` as it is written, without misspellings or short forms."""
        words = [fold(w) for w in name_key(value)]
        return set.intersection(*(self._parts.get(w, set()) for w in words)) if words else set()

    def owner(self, category: str, value: str) -> tuple[str, ...] | None:
        """The one full name this mention refers to, or None when unknown or ambiguous."""
        candidates = self._candidates(value, category)
        return next(iter(candidates)) if len(candidates) == 1 else None

    def resolve(self, key: tuple[str, ...], mention: str | None = None) -> tuple[str, str]:
        """
        (category, value to look up in the vault) for a full name.

        Args:
            key (tuple[str, ...]): The full name, as `owner` gives it.
            mention (str | None): The type of the mention being linked. A doctor's mention takes
                the name's doctor role, never its patient role (D-54); without it, the highest role.

        Returns:
            tuple[str, str]: The role and the full name.
        """
        known = set(self._roles[key])
        for k in self._loose.whole.get(self._loose.words(self._base(key)), ()):
            if k != key and self._fullest(k, mention) == key:    # the same person, written without the initial
                known |= self._roles[k]
        roles = [r for r in known if mention is None or _compatible(mention, r)] or list(known)
        return max(roles, key=_PRIORITY.__getitem__), self._display[key]

    # -- mentions no detector reported -------------------------------------------------------------
    def mentions(self, text: str) -> list[tuple[int, int, bool]]:
        """Capitalized mentions of any known name part: (start, end, review_only). Adjacent
        mentions separated by a space, a comma or a name particle ("Johnson, Mary", "Van der Berg")
        are joined into one; a person's initials are found when they are written with full stops
        ("M.G.") or follow a word such as "initialled"."""
        folded = _fold_text(text)
        hits: list[tuple[int, int, bool]] = []

        def free(s: int, e: int) -> bool:
            return not any(a < e and s < b for a, b, _ in hits)

        for part, pattern in self._part_patterns():
            if part not in folded:
                continue                         # the pattern needs the part's letters: nothing to find
            for m in pattern.finditer(folded):
                if not text[m.start()].isupper() or not free(m.start(), m.end()):
                    continue
                if part in COMMON_WORDS and not labelled_context(text, m.start()) and word_use(text, m.start(), m.end()):
                    continue                     # "Will follow up" after "Will Turner": the word, not the person
                possessive = text[m.end():m.end() + 3] in ("'s ", "’s ") and any(self._base(k)[0] == part for k in self._parts[part])
                hits.append((m.start(), m.end(), part in COMMON_WORDS and not possessive
                             and not labelled_context(text, m.start()) and not person_context(text, m.start(), m.end())))
        hits.sort()
        joined: list[tuple[int, int, bool]] = []
        for s, e, review in hits:
            if joined and _JOIN.fullmatch(folded, joined[-1][1], s):
                ps, _, preview = joined[-1]
                joined[-1] = (ps, e, preview and review)
                continue
            joined.append((s, e, review))
        out = []
        for s, e, review in joined:
            lead = _PARTICLE_BEFORE.search(folded, max(0, s - 24), s)     # "Van der" before "Berg"
            if lead and text[lead.start()].isupper() and self._has_particles(folded[lead.start():s]):
                s = lead.start()
            tail = _INITIAL_AFTER.match(text, e)                          # "Raman P, MD"
            if tail:
                e = tail.end(1)
            out.append((s, e, review))
        hits = out
        for m in re.finditer(r"(?<![\w.])(?:(?:[A-Z]\.){2,4}|[A-Z]{2,4}\b)(?!\w)", text):
            letters = m.group(0).replace(".", "").lower()
            dotted = "." in m.group(0)
            cue = initials_context(text, m.start())
            if not free(m.start(), m.end()) or not (cue or (dotted and letters not in _CLINICAL_INITIALS)):
                continue
            lead = text[max(0, m.start() - 24):m.start()]
            if letters in _DROP and (re.search(r"[^\W\d_a-z][\w'’-]+,[ \t]+$", lead) or not cue and re.search(r"[A-Za-z][a-z]+[ \t]+$", lead)):
                continue                                                  # "Jane Smith, D.O.", "signed by Matteo DeLuca, MD": a credential
            if len(self._candidates(m.group(0))) == 1:
                hits.append((m.start(), m.end(), False))
        return sorted(hits)

    def _part_patterns(self) -> list[tuple[str, re.Pattern]]:
        """
        One compiled pattern per name part, longest part first, made once per index (D-55).

        Returns:
            list[tuple[str, re.Pattern]]: Each part that is not a particle and its pattern.
        """
        if self._compiled is None:
            self._compiled = [(part, re.compile(r"(?<![\w'’-])" + re.escape(part) + r"(?![\w-])(?!['’](?!s\b)\w)"))
                              for part in sorted(self._parts, key=len, reverse=True) if part not in PARTICLES]
        return self._compiled

    def _has_particles(self, lead: str) -> bool:
        words = lead.split()
        return bool(words) and all(w in PARTICLES for w in words) and any(
            all(w in self._base(k) for w in words) for k in self._display)


_PLACE_LIKE = frozenset({"CITY", "LOCATION", "ORGANIZATION", "HOSPITAL", "USERNAME", "STREET"})
_TOWN_BEFORE = re.compile(r"(?i)\b(?:in|to|from|near|at|outside|lives?|town of|city of)[ \t]+(?:the[ \t]+)?$")


def known_as_person(category: str, sources, value: str, text: str, start: int, index: NameIndex) -> bool:
    """A model's town or organisation that is written exactly like a person of this document, or like one part of
    that name ("Any update on MacDougall?" after "Maeve MacDougall"), with nothing before it that speaks of a place."""
    if category not in _PLACE_LIKE or "rules" in sources or not 1 <= len(value.split()) <= 3 or not value[:1].isupper():
        return False
    if _TOWN_BEFORE.search(text[max(0, start - 24):start]) or any(w.casefold() in COMMON_WORDS for w in value.split()):
        return False
    return bool(index.owners_of_parts(value))


_JOIN = re.compile(r",? |(?: (?:de|la|del|della|der|den|van|von|da|di|du|le|dos|das|do|ter|ten|zu))+ ")
_PARTICLE_BEFORE = re.compile(r"(?<![\w'’-])(?:(?:de|la|del|della|der|den|van|von|da|di|du|le|dos|das|do|ter|ten|zu) )+$")
_INITIAL_AFTER = re.compile(r" ([A-Z]\b\.?)(?=,? (?:MD|M\.D\.|DO|D\.O\.|NP|PA|PA-C|RN|PhD)\b)")


def _in_order(value: str) -> str:
    """ "Johnson, Mary A." -> "Mary A. Johnson" and "Hale Jr., Robert" -> "Robert Hale Jr.", as they were written."""
    parts = name_parts(value)
    ends = {"jr": "Jr.", "sr": "Sr."}
    return " ".join([*parts.written, *([ends.get(parts.generation, parts.generation.upper())] if parts.generation else ())])
