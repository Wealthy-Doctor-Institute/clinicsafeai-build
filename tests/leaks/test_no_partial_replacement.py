"""A replacement never starts or ends inside a letter with its accents, and every place in the text the detectors read
points at the whole letter in the file (F-03). Random invented names, always the same ones."""

from __future__ import annotations

import random
import unicodedata

from deid.pipeline import normalize_text
from tests.leaks.test_text_variants import check, rebuilt

MARKS = "\u0300\u0301\u0302\u0303\u0308\u030a\u030c\u0323\u0327\u0328\u0331\u0336"       # some fit no single letter
UNSEEN = "\u200b\u200d\u00ad\u2060\ufe0f"
OPENINGS = ("Patient: {}", "Patient: {}, seen today.", "Dr. {} called.", "Her daughter {} drove.", "Name: {}\r\nMRN: 4482913",
            "Mother: {} (home)", "Seen by Dr. {}\n{} agrees.")


def a_word(rng: random.Random) -> str:
    """ "Ro\u0301n\u0323e\u0308l": a capital and small letters, some with one to three marks."""
    letters = [rng.choice("ABCDEGHKLMNORSTVZ")] + [rng.choice("aeioulnrst") for _ in range(rng.randint(3, 8))]
    return "".join(c + "".join(rng.choices(MARKS, k=rng.choice((0, 0, 0, 1, 1, 2, 3)))) for c in letters)


def cuts(text: str, at: int) -> bool:
    """Whether a border at `at` parts a letter from one of its marks."""
    return 0 < at < len(text) and unicodedata.combining(text[at]) != 0


def test_no_item_starts_or_ends_inside_a_letter():
    rng, whole = random.Random(20261231), 0
    for _ in range(120):
        name = f"{a_word(rng)} {a_word(rng)}{rng.choice(('', '’', '-'))}"
        name = name.rstrip("’-") + (a_word(rng) if name[-1] in "’-" else "")
        text = rng.choice(OPENINGS).replace("{}", name)
        _, _, result = check(text)
        for f in result.findings:
            assert not cuts(text, f.start) and not cuts(text, f.end), (text, text[f.start:f.end])
        assert result.redacted_units["u1"] == rebuilt(text, result)
        whole += name not in result.redacted_units["u1"]
    assert whole >= 110                          # the names are found, so the borders above were looked at


def test_every_place_points_at_whole_letters():
    rng = random.Random(7)
    pool = "aZe 5,\n'" * 3 + "éñ’\u00a0５가かन" + MARKS + UNSEEN + "\u1112\u1161\u11ab\r" + "\u093f"
    for _ in range(3000):
        text = "".join(rng.choices(pool, k=rng.randint(0, 24))).replace("\r", "\r\n")
        folded, removed, places = normalize_text(text)
        seen = "".join(ch for ch in text if ch not in UNSEEN)
        assert removed == len(text) - len(seen)
        assert places.as_written(0, len(folded)) == seen and places.rewrite([]) == seen
        for _ in range(4):
            a = rng.randint(0, len(folded))
            b = rng.randint(a, len(folded))
            start, end = places.original(a, b)
            assert 0 <= start <= end <= len(text)
            if a == b:
                continue
            assert not cuts(text.translate(dict.fromkeys(map(ord, UNSEEN))), len([c for c in text[:end] if c not in UNSEEN])) or folded[b - 1] in " \n"
            na, nb = places.normalized(start, end)
            assert na <= a and b <= nb                                   # the way back takes the same letters, or their whole group
            assert normalize_text(text[start:end])[0] == folded[na:nb]


def test_a_plain_text_is_read_as_it_is():
    text = "Patient seen; BP 120/80, can't sleep.\nPlan: rest."
    folded, removed, places = normalize_text(text)
    assert folded is text and removed == 0 and places.original(3, 9) == (3, 9) and places.normalized(3, 9) == (3, 9)
