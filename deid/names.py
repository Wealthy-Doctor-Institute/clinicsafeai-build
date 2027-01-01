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
- what stands around a name decides before its spelling does (F-07, `deid/people.py`): a name after
  "her husband" is never the patient, two names with a record number of their own are two people, and
  a misspelling is only ever read as the one patient the file is about;
- a person known by one word ("her husband Chris", "Dr. Hale") is followed through the file like a
  full name (F-14);
- a doctor's name is never linked to a patient's or a relative's name, and the reverse;
- a part that is also a common English word ("May", "Will", "Brown") is replaced where the text speaks of
  a person, left as written only where it proves another meaning (deid/word_senses.py), and asked about
  everywhere else (F-02);
- only mentions that start with a capital letter are propagated.

Nothing here derives a token from a value: linking only chooses which value the vault looks up
(invariant 5).
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import lru_cache

from .context import person_context
from .spans import Covered
from .word_senses import another_meaning, said_of_a_person

NAME_TYPES = ("PATIENT", "DOCTOR", "PERSON")
_PRIORITY = {"PATIENT": 3, "DOCTOR": 2, "PERSON": 1}
# How a name is looked up where the text says who it is, in place of its type (`people.mention_of`).
RELATIVE, LABELLED = "RELATIVE", "LABELLED"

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

# Name parts that are also ordinary words in clinical English: a capitalized mention of one of these may
# start a sentence ("May we call...", "Will follow up"), so what stands around it decides.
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
        return mention in ("PERSON", RELATIVE)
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
# What may stand between the cue and the nickname: marks, small words, another nickname before "or". Not a clause:
# "EMS was called, Paul arrived" names Paul, not the patient (F-07).
_TO_ALIAS = r"""(?:[\s:;,"'“‘(/]|\b(?:by|as|an?|the|her|his|names?|nickname|just|simply|also|either|or|and|staff|family|friends|at|home|used)\b|""" \
            r"""(?-i:[A-Z][\w'’-]*)(?=["”’)]*[ \t]*(?:,|/|or\b|and\b)))*$"""
_ALIAS_CUE = re.compile(
    r"(?i)\b(?:(?:prefers? to be called|likes? to be called|goes by|known as|a\.?k\.?a\.?|alias|nick-?names?)\b\.?" + _TO_ALIAS
    + r"""|(?:call(?:s|ed)? (?:her|him|them|me)|(?:she|he|they|patient|pt) (?:is|was) called)[\s:"'“‘(]*$)""")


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


def _slip_keys(base: tuple[str, ...]) -> list[tuple]:
    """Keys two names share when `_misspelt` can call them one: as many words, the same words between the
    first and the last, a first name of the same letters in some order, and a surname that is the same with
    at most one letter left out of each. Without the surname every "Ann" of a long list is compared with
    every other (F-37)."""
    last = base[-1]
    shared = len(base), "".join(sorted(base[0])), base[1:-1]
    return [(*shared, short) for short in {last, *(last[:i] + last[i + 1:] for i in range(len(last)))}]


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


@dataclass(frozen=True)
class Named:
    """
    One name found in a file and what the text says about it there (`deid/people.py`).

    Args:
        category (str): Its type.
        value (str): The name as written.
        at (tuple[int, int]): Its place in the file, in reading order.
        listed (bool): True for a name that fills a cell of a table: two different ones are two people (D-70).
        kin (frozenset[str]): The family words beside it ("husband"), "column" in a column of relatives, "of" after
            "wife of".
        own (bool): True right after a patient label.
        alias (bool): True for a nickname of the patient ("goes by Majo").
        title (bool): True with a title: one word is then a name.
        numbers (frozenset[str]): The record numbers and dates of birth beside it (`people.number_beside`).
    """
    category: str
    value: str
    at: tuple[int, int] = (0, 0)
    listed: bool = False
    kin: frozenset[str] = frozenset()
    own: bool = False
    alias: bool = False
    title: bool = False
    numbers: frozenset[str] = frozenset()


class NameIndex:
    """The people named in one document and the parts of their names. Names are compared without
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
        self._by_word: dict[str | None, list[tuple[int, str, re.Pattern]]] | None = None     # the same by first word
        # What the text says about a name (F-07), by its key:
        self._listed: set[tuple[str, ...]] = set()               # it fills a cell of a table
        self._kin: dict[tuple[str, ...], set[str]] = {}          # a relative, with the family words it stands after
        self._own: set[tuple[str, ...]] = set()                  # a patient label stands before it
        self._numbers: dict[tuple[str, ...], set[str]] = {}      # record numbers and dates of birth beside it
        self._since: dict[tuple[str, ...], tuple[int, int]] = {}         # where it is first named
        self._found: dict[tuple[str, str], set[tuple[str, ...]]] = {}    # what _candidates gave (D-58)

    @classmethod
    def of(cls, names: Iterable[Named]) -> NameIndex:
        """
        The index of a file.

        Args:
            names (Iterable[Named]): Every name found in it, in any order.

        Returns:
            NameIndex: The full names, the fullest form of each first, then the people known by one word: a relative, or a
                name after a label or a title, that is no mention of somebody named in full.
        """
        index, names = cls(), sorted(names, key=lambda n: n.at)
        full = [(n, len(name_key(n.value))) for n in names]
        entries = index._entries([n for n, words in full if words >= 2])
        for key, n in entries:
            index._note(key, n)
        for key, n in sorted(entries, key=lambda entry: (-len(cls._base(entry[0])), entry[0] not in index._own)):
            index._add(key, n)
        for n in (n for n, words in full if words == 1 and (n.kin or n.own or n.title) and not n.alias):
            mention = RELATIVE if n.kin else LABELLED if n.own and n.category != "DOCTOR" else n.category
            whose = index._candidates(n.value, mention)
            if mention == RELATIVE:
                whose = {k for k in whose if n.kin & index._kin[k]} or n.kin == {"of"} and index._parts.get(fold(name_key(n.value)[0]))
            if not whose:
                index._note(key := cls._key(n.value), n)
                index._add(key, n)
        patients = index.patients()
        for n in names:
            if n.alias and n.category != "DOCTOR" and len(patients) == 1 and len(key := cls._key(n.value)) == 1:
                index._part(key[0], next(iter(patients)))
        return index

    def _entries(self, names: list[Named]) -> list[tuple[tuple[str, ...], Named]]:
        """The key of each full name. A relative with the very name of the patient is somebody else ("her daughter Mary
        Stewart") and gets a key of their own; after the relative is named, a name a model calls the patient's is theirs."""
        first: dict[tuple[str, ...], tuple[int, int]] = {}
        patients: set[tuple[str, ...]] = set()
        for n in names:
            key = self._key(n.value)
            if n.kin - {"column", "of"}:
                first.setdefault(key, n.at)
            elif n.category == "PATIENT" and (n.own or key not in first):
                patients.add(key)
        out = []
        for n in names:
            key = self._key(n.value)
            if "of" in n.kin or n.kin == {"column"} and key in patients:        # one patient is another's contact in a list
                n = replace(n, kin=frozenset())
            if n.kin and key in patients:
                key += ("=",)
            elif key in first and key not in patients and n.category == "PATIENT":
                n = replace(n, category="PERSON")
            out.append((key, n))
        return out

    def _note(self, key: tuple[str, ...], name: Named) -> None:
        """Keeps what the text says about a name, before any two names are compared."""
        if name.category not in NAME_TYPES:
            return
        if name.listed:
            self._listed.add(key)
        if name.kin:
            self._kin.setdefault(key, set()).update(name.kin)
        if name.own and name.category != "DOCTOR":
            self._own.add(key)
        if name.numbers:
            self._numbers.setdefault(key, set()).update(name.numbers)
        self._since[key] = min(name.at, self._since.get(key, name.at))

    def _two(self, one: tuple[str, ...], other: tuple[str, ...]) -> bool:
        """Whether the text says that two names are two people, however alike they are written: both fill a cell of a
        table, one is a relative and the other is not, or each has a record number or a date of birth of its own."""
        if one in self._listed and other in self._listed or (one in self._kin) != (other in self._kin):
            return True
        mine, theirs = self._numbers.get(one, ()), self._numbers.get(other, ())
        for kind in ("mrn ", "dob "):
            a, b = ({n for n in numbers if n.startswith(kind)} for numbers in (mine, theirs))
            if a and b:
                return a.isdisjoint(b)
        return False

    def _slip_for(self, key: tuple[str, ...]) -> bool:
        """Whether a name without a label or number of its own can be this one misspelled: only the one patient a file is
        about is written wrongly and meant all the same. "Mary Andersen" and "Mary Anderson" are two people elsewhere."""
        one = self._own or self._numbers.keys()
        return len(one) < 50 and {self._person(k) for k in one} == {self._person(key)}

    def _may_slip(self, key: tuple[str, ...], category: str) -> bool:
        return category != "DOCTOR" and not any(key in known for known in (self._own, self._numbers, self._kin))

    def _person(self, key: tuple[str, ...]) -> tuple:
        return self._loose.words(self._base(key)), self._generation(key)

    def _same_person(self, key: tuple[str, ...], category: str) -> tuple[str, ...] | None:
        """An indexed name that `key` is another spelling of: the same letters without umlauts
        ("Mueller"), the given names alone ("Mary Ann" for "Mary Ann Whitfield"), or the one patient's name
        misspelled with the first name intact ("Maira Gonzales"). Never one without an initial that `key` has,
        never a doctor for a patient, and never one the text says is somebody else (`_two`)."""
        base, gen = self._base(key), self._generation(key)
        if len(base) == 2 and base[0] == "don" and key not in self._listed:     # "Don Carlos", after "Carlos Ruiz"
            called = {k for k in self._parts.get(base[1], ()) if self._base(k)[0] == base[1]}
            if len(called) == 1:
                return next(iter(called))
        found = set()
        none: set[tuple[str, ...]] = set()
        for k in self._loose.whole.get(self._loose.words(base), none) | self._exact.starts.get(base, none) | self._slipped(base):
            b = self._base(k)
            if b == base or self._two(key, k) or not self._plays(k, category):
                continue
            if gen and self._generation(k) not in ("", gen) or Counter(self._letters(key)) - Counter(self._letters(k)):
                continue
            if tuple(map(_translit, b)) == tuple(map(_translit, base)) or (len(b) > len(base) and b[:len(base)] == base) \
                    or _misspelt(b, base) and self._may_slip(key, category) and self._slip_for(k):
                found.add(k)
        found = {self._fullest(k) for k in found}
        return next(iter(found)) if len(found) == 1 else None

    def _slipped(self, base: tuple[str, ...]) -> set[tuple[str, ...]]:
        """The indexed names that a typing slip could turn into this one."""
        return set().union(*(self._slips.get(form, ()) for form in _slip_keys(base)))

    def __bool__(self) -> bool:
        return bool(self._display)

    # -- keys -----------------------------------------------------------------------------------
    _key = staticmethod(full_key)

    @staticmethod
    def _base(key: tuple[str, ...]) -> tuple[str, ...]:
        end = len(key)
        while end and key[end - 1][0] in "^~=":
            end -= 1
        return key[:end]

    @staticmethod
    def _letters(key: tuple[str, ...]) -> list[str]:
        """The initials of a key: ["a"] for "John A. Smith"."""
        return [part[1:] for part in key if part[0] == "^"]

    @staticmethod
    def _generation(key: tuple[str, ...]) -> str:
        return next((part[1:] for part in reversed(key) if part[0] == "~"), "")

    def add(self, category: str, value: str, listed: bool = False) -> None:
        """
        Index a full name (two or more words after dropping titles and initials).

        Args:
            category (str): Its type; anything but a name is left out. A patient's counts as labelled.
            value (str): The name as written.
            listed (bool): True for a name that fills a cell of a table. Two different names in a list are
                two people, however alike they are written (D-70).
        """
        key = self._key(value)
        if len(self._base(key)) >= 2:
            name = Named(category, value, listed=listed, own=category == "PATIENT")
            self._note(key, name)
            self._add(key, name)

    def _add(self, key: tuple[str, ...], name: Named) -> None:
        """Indexes a name `_note` has seen, under its own key or that of the person it is another spelling of."""
        if name.category not in NAME_TYPES:
            return
        base = self._base(key)
        if key not in self._display and len(base) > 1 and (same := self._same_person(key, name.category)) is not None:
            self._alias[key] = same                # another spelling of a name already indexed
            self._since[same] = min(self._since[same], self._since[key])
            if key in self._listed:
                self._listed.add(same)
            key, base = same, base + self._base(same)
        self._roles.setdefault(key, set()).add(name.category)
        self._compiled = self._by_word = None
        self._found.clear()
        if key not in self._display:
            self._display[key] = (" ".join(name.value.replace(",", " ").split()) if "," not in name.value
                                  else _in_order(name.value))
            if len(base) > 1:
                self._place(key)
        for part in base:
            self._part(part, key)

    def _part(self, part: str, key: tuple[str, ...]) -> None:
        """Notes that a word, and each half of one with a hyphen, is part of a person's name."""
        self._compiled = self._by_word = None
        self._found.clear()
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
        for form in _slip_keys(base):
            self._slips.setdefault(form, set()).add(key)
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
        """Whether a mention of this kind can mean this person. A name in a relative's place means a relative, and one
        with a patient label never does."""
        if category in (RELATIVE, LABELLED) and (category == RELATIVE) != (key in self._kin):
            return False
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
                "John B. Smith"), or when the text says that they are two people (`_two`).
        """
        same = self._loose.whole.get(self._loose.words(self._base(key)), ())
        if len(same) < 2:
            return key
        mine, gen = Counter(self._letters(key)), self._generation(key)
        more = {k: letters for k in same if self._generation(k) == gen and self._plays(k, category) and not self._two(key, k)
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
        # "Mary Stewart" can be the patient and her daughter: then it is both, not the one written exactly so.
        twins = len({k in self._kin for k in pool}) == 2
        whole = self._fullest(key, category) if key in self._display and not twins else None
        pool = {self._fullest(k, category) for k in pool}
        # A doctor known only as "Dr. Lee" is not meant by "Lee" alone where somebody else has the name too.
        doctor = category != "DOCTOR" and whole in pool and len(self._base(whole)) == 1 and self._roles[whole] == {"DOCTOR"}
        return {whole} if whole in pool and not doctor else pool     # written exactly like one of them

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
        """The people a mention can mean by its spelling, kept while the index is the same (D-58)."""
        if (value, category) not in self._found:
            self._found[value, category] = self._by_name(value, category) or self._by_initials(value, category)
        return self._found[value, category]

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
            pool = spelling.whole.get(mine, none) if len(base) > 1 else none
            if gen:
                pool = {k for k in pool if self._generation(k) in ("", gen)}
                exact = {k for k in pool if self._generation(k) == gen}
                pool = exact or pool
            if pool := self._meant(key, pool, category):
                return pool
            if len(base) == 1:
                pool = spelling.parts.get(mine[0], none)
                if lead:
                    pool = {k for k in pool if (self._base(k)[0][:1] if len(self._base(k)) > 1 else (self._letters(k) or lead)[0]) == lead[0]}
            else:                                            # then "Mary Ann", then "Ann Whitfield"
                pool = spelling.outer.get((mine[0], mine[-1])) or spelling.starts.get(mine) or spelling.ends.get(mine, none)
            if pool := self._meant(key, pool, category):
                return pool
        if len(base) == 1 and len(base[0]) >= 3:            # a short form of a given name: "Mari" for "Maria"
            if pool := self._meant(key, self._short.get(base[0], none), category):
                return pool
        if len(base) >= 2 and category not in (RELATIVE, LABELLED, "DOCTOR"):      # "Maira Gonzales" for "Maria Gonzalez"
            return self._meant(key, {k for k in self._slipped(base) if self._slip_for(k)
                                     and _misspelt(self._base(k), base) and (not gen or self._generation(k) in ("", gen))}, category)
        return set()

    def owners_of_parts(self, value: str) -> set[tuple[str, ...]]:
        """The full names that hold every word of `value` as it is written, without misspellings or short forms."""
        words = [fold(w) for w in name_key(value)]
        return set.intersection(*(self._parts.get(w, set()) for w in words)) if words else set()

    def parts_played(self, value: str) -> tuple[bool, bool]:
        """Whether one word is somebody's first name here, and whether it is somebody's surname."""
        word = name_key(value)
        people = [b for k in self.owners_of_parts(value) if len(b := self._base(k)) >= 2] if len(word) == 1 else []
        return any(fold(b[0]) == fold(word[0]) for b in people), any(fold(b[-1]) == fold(word[0]) for b in people)

    def names_a_patient(self, value: str) -> bool:
        """Whether `value` is part of a name somebody other than a clinician has here: the patient or a relative."""
        return any(self._roles[key] != {"DOCTOR"} for key in self.owners_of_parts(value))

    def owner(self, category: str, value: str) -> tuple[str, ...] | None:
        """The one person this mention refers to, or None when unknown or ambiguous."""
        return self.who(category, value)[0]

    def who(self, mention: str, value: str, at: tuple[int, int] | None = None,
            kin: frozenset[str] = frozenset()) -> tuple[tuple[str, ...] | None, bool]:
        """
        Who a mention refers to where it stands (F-07).

        A word means the person who was named by this very word before it. So "Chris" after "her husband Chris" is the
        husband, not the patient Christine, and "Chris" before he is named can be either. Nobody is guessed: a mention
        that can be two people gets a code of its own, which gives back what was written.

        Args:
            mention (str): How it is looked up (`people.mention_of`).
            value (str): The mention as written.
            at (tuple[int, int] | None): Its place in the file; None when it is not known.
            kin (frozenset[str]): The family words beside it, for a name in a relative's place.

        Returns:
            tuple[tuple[str, ...] | None, bool]: The person, or None; and True when it has to be asked about, because it
                can be the patient and a code of its own would be the relative's.
        """
        people = self._candidates(value, mention)
        if mention == RELATIVE:
            people = {k for k in people if kin & self._kin[k]}
            if not people and kin == {"of"}:                     # "daughter of Christine": the patient's own word
                return self.who("PERSON", value, at)
        elif mention != LABELLED and people:
            key = self._key(value)
            before = {k for k in people if at is None or self._since[k] < at}
            called = {k for k in people if k in self._kin and k[:len(k) - (k[-1] == "=")] == key}     # relatives with this very name
            patients = {k for k in people - called if "PATIENT" in self._roles[k]}
            # In a list, another row's "Paul" says nothing about this one: its own code gives back what was written.
            ask = any(self._kin[k] != {"column"} for k in called)
            shorter = len(key) == 1 and mention != "DOCTOR" and self._meant(key, self._short.get(key[0], set()), mention) - people
            if shorter and all(self.category_of(k) == "DOCTOR" for k in before):
                return None, ask                                 # "Chris" of a Christine, before a Chris is named
            if called and patients and called & before:
                return None, ask                                 # "Robert", after "his son Robert", of a Robert Hale
            if called:
                people = (people - called if patients else called) or called
        return (next(iter(people)) if len(people) == 1 else None), False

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
        roles = [r for r in known if mention is None or _compatible("PATIENT" if mention == LABELLED else mention, r)] or list(known)
        return max(roles, key=_PRIORITY.__getitem__), self._display[key]

    # -- mentions no detector reported -------------------------------------------------------------
    def mentions(self, text: str) -> list[tuple[int, int, bool]]:
        """Capitalized mentions of any known name part: (start, end, review_only). Adjacent
        mentions separated by a space, a comma or a name particle ("Johnson, Mary", "Van der Berg")
        are joined into one; a person's initials are found when they are written with full stops
        ("M.G.") or follow a word such as "initialled". A part that is also an ordinary word is left
        out only where the text proves that it is used as one (F-02)."""
        folded = _fold_text(text)
        hits: list[tuple[int, int, str]] = []
        covered = Covered()                      # the places of `hits`, so none is read again (F-37)

        def free(s: int, e: int) -> bool:
            return not covered.overlaps(s, e)

        words: dict[str, list[int]] = {}          # where each word starts: a part is looked for at its first word only
        for word in _WORD_AT.finditer(folded):
            words.setdefault(word.group(), []).append(word.start())
        for part, pattern in self._parts_among(words):
            for m in _found(part, pattern, folded, words):
                if text[m.start()].isupper() and free(m.start(), m.end()):
                    covered.add(m.start(), m.end())
                    hits.append((m.start(), m.end(), self._sense(part, text, m.start(), m.end())))
        hits.sort()
        joined: list[tuple[int, int, str]] = []
        for s, e, sense in hits:
            if joined and _JOIN.fullmatch(folded, joined[-1][1], s):
                ps, _, before = joined[-1]
                # "JAMES BROWN STOOL X2": a word beside another part of the name is the name, unless the name has it already
                # ("MAY CHEN MAY NEED REPEAT LABS")
                again = sense == "word" and folded[s:e] in folded[ps:joined[-1][1]].split()
                if "word" not in (before, sense) or text[joined[-1][1]:s] == " " and not again:
                    joined[-1] = (ps, e, "person" if "person" in (before, sense) else "unclear")
                    continue
            joined.append((s, e, sense))
        joined = [(s, e, sense == "unclear") for s, e, sense in joined if sense != "word"]
        out = []
        for s, e, review in joined:
            lead = _PARTICLE_BEFORE.search(folded, max(0, s - 24), s)     # "Van der" before "Berg"
            if lead and text[lead.start()].isupper() and self._has_particles(folded[lead.start():s]):
                s = lead.start()
            tail = _INITIAL_AFTER.match(text, e)                          # "Raman P, MD"
            if tail:
                e = tail.end(1)
            out.append((s, e, review))
        hits, covered = out, Covered((s, e) for s, e, _ in out)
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
                covered.add(m.start(), m.end())
                hits.append((m.start(), m.end(), False))
        return sorted(hits)

    def _sense(self, part: str, text: str, start: int, end: int) -> str:
        """What a capitalised mention of a name part is: the "person", a "word" the text proves to be one, or "unclear"."""
        if part not in COMMON_WORDS or labelled_context(text, start):
            return "person"
        if another_meaning(text, start, end):
            return "word"                        # "Will follow up" after "Will Turner", "Brown sputum" after "James Brown"
        called = text[end:end + 3] in ("'s ", "’s ") and any(self._base(k)[0] == part for k in self._parts[part])
        return "person" if called or person_context(text, start, end) or said_of_a_person(text, end) else "unclear"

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

    def _parts_among(self, words: Iterable[str]) -> list[tuple[str, re.Pattern]]:
        """The patterns of the name parts that start with one of these words, longest part first. Trying every part on every
        text made a list of 3,000 patients take nine million tries (F-37)."""
        if self._by_word is None:
            self._by_word = {}
            for rank, (part, pattern) in enumerate(self._part_patterns()):
                first = _LEADING_WORD.match(part)
                self._by_word.setdefault(first.group() if first else None, []).append((rank, part, pattern))
        found = [entry for word in (None, *words) for entry in self._by_word.get(word, ())]
        return [(part, pattern) for _, part, pattern in sorted(found, key=lambda entry: entry[0])]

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


_WORD_AT = re.compile(r"(?<![\w'’-])\w+")
_LEADING_WORD = re.compile(r"\w+")


def _found(part: str, pattern: re.Pattern, folded: str, words: dict[str, list[int]]):
    """`pattern.finditer(folded)` for a name part, tried only where its first word stands: one pass over the
    text for each name made the time grow with names times length (F-37)."""
    first = _LEADING_WORD.match(part)
    if first is None:
        yield from pattern.finditer(folded)
        return
    end = 0
    for at in words.get(first.group(), ()):
        if at >= end and (m := pattern.match(folded, at)):
            end = m.end()
            yield m


_JOIN = re.compile(r",? |(?: (?:de|la|del|della|der|den|van|von|da|di|du|le|dos|das|do|ter|ten|zu))+ ")
_PARTICLE_BEFORE = re.compile(r"(?<![\w'’-])(?:(?:de|la|del|della|der|den|van|von|da|di|du|le|dos|das|do|ter|ten|zu) )+$")
_INITIAL_AFTER = re.compile(r" ([A-Z]\b\.?)(?=,? (?:MD|M\.D\.|DO|D\.O\.|NP|PA|PA-C|RN|PhD)\b)")


def _in_order(value: str) -> str:
    """ "Johnson, Mary A." -> "Mary A. Johnson" and "Hale Jr., Robert" -> "Robert Hale Jr.", as they were written."""
    parts = name_parts(value)
    ends = {"jr": "Jr.", "sr": "Sr."}
    return " ".join([*parts.written, *([ends.get(parts.generation, parts.generation.upper())] if parts.generation else ())])
