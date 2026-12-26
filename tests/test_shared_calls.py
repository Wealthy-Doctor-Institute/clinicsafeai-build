"""Short neighbouring texts share one model call (deid/shared_calls.py, NFR-002, R4.3, D-58).

A stand-in model that knows a few words: what it finds in a shared call must land in the text it came
from, and whatever a shared call is not sure of is asked again alone. Synthetic data only."""

import pytest

from deid.shared_calls import SharedCalls, SharingArgs

ARGS = SharingArgs(size=60, floor=0.15, watch=0.05, sure=0.5)


class Model:
    """Finds words with a score, lower when other text is around them."""

    def __init__(self, alone: dict[str, float], shared: dict[str, float] | None = None, spans=()) -> None:
        self.alone, self.shared, self.spans = alone, alone if shared is None else shared, list(spans)
        self.asked: list[str] = []

    def __call__(self, text: str):
        self.asked.append(text)
        scores = self.shared if "\n" in text else self.alone
        for word, score in scores.items():
            start = text.find(word)
            while start >= 0:
                yield start, start + len(word), "person name", score
                start = text.find(word, start + 1)
        if "\n" in text:
            yield from self.spans


def found(calls: SharedCalls, texts: list[str]) -> list[list[str]]:
    with calls.over(texts):
        return [[text[s:e] for s, e, _, _ in calls.predict(text)] for text in texts]


def test_nfr_002_texts_that_fit_are_read_in_one_call_and_spans_go_back_to_their_text():
    model = Model({"Maria": 0.9, "Okafor": 0.8})
    texts = ["Seen by Okafor", "Maria called", "No change", "Maria and Okafor"]
    assert found(SharedCalls(model, ARGS), texts) == [["Okafor"], ["Maria"], [], ["Maria", "Okafor"]]
    assert model.asked == ["\n".join(texts)]


def test_a_call_holds_no_more_text_than_its_size_and_the_same_text_once():
    model = Model({"Maria": 0.9})
    texts = ["Maria " + "x" * 30, "same line", "same line", "y" * 40, "z" * 80]
    assert found(SharedCalls(model, ARGS), texts)[0] == ["Maria"]
    assert model.asked == [texts[0] + "\nsame line", texts[3], texts[4]]


def test_r4_3_a_text_the_shared_call_is_unsure_of_is_asked_alone():
    model = Model(alone={"Rachel": 0.98, "Tom": 0.9}, shared={"Rachel": 0.08, "Tom": 0.9})
    texts = ["Thanks, Rachel", "Tom can pick it up", "No change"]
    assert found(SharedCalls(model, ARGS), texts) == [["Rachel"], ["Tom"], []]
    assert model.asked == ["\n".join(texts), "Thanks, Rachel"]


def test_r4_3_a_span_that_runs_over_the_end_of_a_line_asks_each_line_alone():
    texts = ["Maria", "Okafor", "Plan"]
    model = Model(alone={"Maria": 0.9, "Okafor": 0.9}, shared={}, spans=[(0, 12, "person name", 0.99)])
    assert found(SharedCalls(model, ARGS), texts) == [["Maria"], ["Okafor"], []]
    assert model.asked[1:] == ["Maria", "Okafor"]


def test_a_candidate_the_caller_can_settle_asks_for_no_second_look():
    texts = ["Pt seen today", "Thanks, Rachel"]
    model = Model(alone={"Rachel": 0.98, "Pt": 0.2}, shared={"Rachel": 0.08, "Pt": 0.1})
    calls = SharedCalls(model, ARGS)
    with calls.over(texts, settled=lambda text, start, end, label: text[start:end] == "Pt"):
        assert [calls.predict(text) for text in texts] == [[], [(8, 14, "person name", 0.98)]]
    assert model.asked[1:] == ["Thanks, Rachel"]


def test_scores_below_the_floor_are_never_handed_on():
    model = Model({"Maria": 0.1})
    assert found(SharedCalls(model, ARGS), ["Maria", "plan"]) == [[], []]
    calls = SharedCalls(model, ARGS)
    assert calls.predict("Maria") == []


def test_a_shared_call_that_fails_leaves_each_text_to_its_own_call():
    def ask(text):
        if "\n" in text or text == "bad":
            raise RuntimeError("model failure")
        return [(0, len(text), "person name", 0.9)]

    calls = SharedCalls(ask, ARGS)
    with calls.over(["Maria", "Okafor"]):
        assert calls.predict("Maria") == [(0, 5, "person name", 0.9)]
    with calls.over(["Maria", "bad"]):
        with pytest.raises(RuntimeError):
            calls.predict("bad")


def test_nothing_of_a_file_is_kept_afterwards():
    calls = SharedCalls(Model({"Maria": 0.9}), ARGS)
    with pytest.raises(KeyError):
        with calls.over(["Maria", "plan"]):
            calls.predict("Maria")
            raise KeyError
    assert calls._work is None


@pytest.mark.parametrize("line, date", [
    ("Collected: 13-Feb-2024 06:26", "13-Feb-2024"), ("Seen 9/5 12:51", "9/5"), ("On Jul 24 2025, 10:38 PM", "Jul 24 2025"),
    ("Seen 04/02/2026 at 7:05 a.m.", "04/02/2026"), ("Seen 04/02/2026", "04/02/2026"), ("Drawn 06:26", None)])
def test_d58_the_time_of_day_is_not_taken_with_a_date(line, date):
    """A shared call reads "13-Feb-2024 06:26" as one date where the line's own call reads the day alone."""
    from deid.pipeline import DeidConfig, Deidentifier

    start = next(i for i, ch in enumerate(line) if ch.isdigit() or line[i:].startswith("Jul"))
    detector = Deidentifier(DeidConfig(engines=("rules",)))
    s, e, ent = detector._shaped(line, [], start, len(line), "DATE", "gliner2")
    assert (line[s:e] if detector._as_written(line, s, e, ent, False) is False else None) == date
