"""Running each rule only where its words stand gives what running it everywhere gives (NFR-002;
deid/rule_runner.py). Synthetic data only."""
import re

import pytest

from deid.chart_patterns import CHART_PATTERNS
from deid.precision import _CLINICAL_PATTERNS
from deid.recognizers import _PATTERNS
from deid.rule_runner import Rules, first_words, needed_words
from deid.synth import SyntheticCorpus
from deid.synth_dev import DevCorpus
from deid.synth_dev2 import SecondCorpus
from deid.synth_tricky import cases

RULES = [pattern for _, pattern, _ in CHART_PATTERNS] + [pattern for _, pattern, _ in _PATTERNS] + [p.pattern for p in _CLINICAL_PATTERNS]


def everywhere(patterns, text):
    return [(n, m.span(), m.groups()) for n, p in enumerate(patterns) for m in re.finditer(p, text)]


def found(rules, text):
    return [(n, m.span(), m.groups()) for n, m in rules.matches(text)]


@pytest.mark.parametrize("pattern, needed", [
    (r"\b(?i:daughter|son)[ ](?P<n>[A-Z]\w+)", {"\x01daughter\x01 ", "\x01son\x01 "}), (r"\bMRN?\b[ ]\d+", {"\x01mr\x01 ", "\x01mrn\x01 "}), (r"(?i)\bs/p[ ]fall", {"\x01s\x01/\x01p\x01 \x01fall"}),
    (r"[Dd]rop(?:ped|s)?[ ]off", {" \x01off"}), (r"(?:ab|cd)+x{2,}", {"ab", "cd"}), (r"(?:grand)?son\d", {"son"}),
    (r"\d{3}\d{4}", None), (r"[A-Z]\w+", None), (r"(?:MRN)?\d+", None), (r"(?:MRN|\d+)", None)])
def test_nfr002_the_words_a_pattern_needs(pattern, needed):
    assert needed_words(pattern) == needed


@pytest.mark.parametrize("pattern, first", [
    (r"\b(?i:daughter|son)[ ]\w+", {"daug", "son "}), (r"\bMRN?\b[ ]\d+", {"mr ", "mrn "}), (r"\b(?:no|n)\d", {"no", "n"}), (r"\b(?i:(?:step|grand)?(?:mother|ma)|pal)[ ]x", {"step", "gran", "moth", "ma x", "pal "}),
    (r"(?i:daughter|son)", None), (r"\b\d+", None), (r"\b(?:MRN)?\d+", None), (r"(?<!x)\bson", None)])
def test_nfr002_the_words_every_match_begins_with(pattern, first):
    assert first_words(pattern) == first


@pytest.mark.parametrize("text", ["ſon Lee and \u212aIM, İnsurance son", "İİİ son Kim", "SON son sons grandson", "son-son son", "5 \u03bcg a day, son"])
def test_nfr002_odd_letters_and_words_that_follow_each_other(text):
    patterns = [r"(?i)\bson\b", r"(?i)kim", r"(?i)insurance", r"(?i)\d µg", r"\b(?i:son)(?:[- ](?i:son))?"]
    assert found(Rules(patterns), text) == everywhere(patterns, text)


def test_nfr002_every_rule_finds_what_it_finds_everywhere():
    rules = Rules(RULES)
    charts = [c.note.text for c in DevCorpus(3).generate(25) + SecondCorpus(3).generate(22)]
    texts = [n.text for n in SyntheticCorpus(3).generate(15)] + charts + [c.note.text for c in cases()]
    texts += [t.upper() for t in texts[:62]] + [t.lower() for t in texts[:62]] + ["\n".join(charts)[:9000]]
    for text in texts:
        assert found(rules, text) == everywhere(RULES, text)
