"""Speed without a change in output (NFR-002, R4.3, D-55). Synthetic data only; rules detector.

A decision works the file out again, but the second check is a pure function of a line's shared text
and its protected ranges, so a line whose shared text did not change is not checked again: the cache
lives as long as the job (like a model's key and value cache across decoding steps). Every test here
compares against the engine with the cache emptied before each pass, which is what 1.3.1 did.
"""

import hashlib

import pytest

from contracts import CanonicalDocument, ContentUnit, Locator
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault

LINES = [
    "Patient: Maria Gonzalez  MRN: 4482913",
    *[f"Visit {n}: knee aspiration; methotrexate 15 mg weekly; seen with her daughter alicia." for n in range(30)],
    "Signed: m. gonzalez",
    "Called Gonzalez back about the refill on 11/20/2026.",
    "Met with nurse grace about the plan.",
]


def make_doc(lines: list[str], job_id: str = "job-s") -> CanonicalDocument:
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units)


def engine() -> ClinicPrivacyEngine:
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def counted(eng: ClinicPrivacyEngine, monkeypatch) -> list[str]:
    """Every text the second check reads."""
    calls: list[str] = []
    real = eng._deid.residual
    monkeypatch.setattr(eng._deid, "residual", lambda output, protected: (calls.append(output), real(output, protected))[1])
    return calls


def decide_all(eng: ClinicPrivacyEngine, doc: CanonicalDocument, forget_each_pass: bool = False):
    if forget_each_pass:                                   # 1.3.1: the cache emptied at every pass
        real = eng._refresh

        def fresh(job, *a, **k):
            job.verified.clear()
            return real(job, *a, **k)
        eng._refresh = fresh
    result = eng.process_document(doc)
    for f in [f for f in result.findings if f.status == "review"]:
        result = eng.apply_decision(result, f.finding_id, "remove")
    return result


def state(result) -> list[tuple]:
    return [(f.unit_id, f.start, f.end, f.category, f.status, f.review_reason) for f in result.findings]


def test_nfr_002_d55_a_name_decision_checks_only_lines_whose_shared_text_changed(monkeypatch):
    eng, doc = engine(), make_doc(LINES)
    result = eng.process_document(doc)
    calls = counted(eng, monkeypatch)
    before = dict(result.redacted_units)
    target = next(f for f in result.findings if f.status == "review")
    after = eng.apply_decision(result, target.finding_id, "remove")
    changed = {u for u in after.redacted_units if after.redacted_units[u] != before[u]}
    assert changed and len(calls) <= 2 * len(changed) + 2          # was every line of the file
    assert len(calls) < len(doc.units) // 4


def test_r4_3_d55_the_cache_changes_no_output_and_no_finding():
    doc = make_doc(LINES)
    cached, plain = decide_all(engine(), doc), decide_all(engine(), make_doc(LINES, "job-p"), forget_each_pass=True)
    assert cached.redacted_units.keys() == plain.redacted_units.keys()
    assert state(cached) == state(plain) and cached.gate == plain.gate
    for unit_id, text in cached.redacted_units.items():          # codes differ between vaults; their places do not
        assert len(text.split("[")) == len(plain.redacted_units[unit_id].split("["))


def test_d55_the_cache_is_bounded_and_dropped_with_the_job():
    eng, doc = engine(), make_doc(LINES)
    eng.cache.verified_max = 8
    eng.process_document(doc)
    assert len(eng._jobs[doc.job_id].verified) <= 8
    eng.forget(doc.job_id)
    assert doc.job_id not in eng._jobs


@pytest.mark.parametrize("action", ["keep", "remove"])
def test_d25_d55_a_kept_item_stays_kept_through_cached_passes(action):
    eng, doc = engine(), make_doc(LINES)
    result = eng.process_document(doc)
    alicia = [f for f in result.findings if f.status == "review" and "alicia" in doc.units[int(f.unit_id[1:])].text[f.start:f.end]]
    result = eng.apply_decision(result, alicia[0].finding_id, action, scope="same")
    result = eng.apply_decision(result, alicia[0].finding_id, "reopen", scope="same")
    assert {f.status for f in result.findings if f.finding_id in {a.finding_id for a in alicia}} == {"review"}
    result = eng.apply_decision(result, alicia[0].finding_id, action, scope="same")
    shown = "\n".join(result.redacted_units.values())
    assert (shown.count("alicia") == 30) == (action == "keep")


def test_d55_the_name_linker_reports_no_change_on_a_settled_file():
    # The patient's full name also stands after "her daughter": each pass made it a relative and then
    # the patient again, and said so; every decision then worked the whole file out twice (1.3.1).
    # Since F-07 the daughter is somebody else, and the last line, which can be either, is asked about.
    eng = engine()
    doc = make_doc(["Patient: Mary Stewart  MRN: 4482913", "Spoke with her daughter Mary Stewart about meds.",
                    "Mary Stewart called back."])
    result = eng.process_document(doc)
    job = eng._jobs[doc.job_id]
    findings = list(result.findings)
    assert [eng._link_names(job, findings) for _ in range(3)] == [False, False, False]
    stewart = [f for f in findings if "Stewart" in doc.units[int(f.unit_id[4:])].text[f.start:f.end]]
    assert [(f.category, f.status) for f in stewart] == [("PATIENT", "auto"), ("PERSON", "auto"), ("PERSON", "review")]


def test_d55_name_part_patterns_are_made_once_and_find_the_same_mentions():
    from deid.names import NameIndex
    index = NameIndex()
    index.add("PATIENT", "Maria Gonzalez")
    index.add("DOCTOR", "Dr. Sarah Lee")
    text = "Gonzalez saw Lee; Maria called. Lee's note."
    first = index.mentions(text)
    compiled = index._part_patterns()
    assert index.mentions(text) == first and index._part_patterns() is compiled
    index.add("PERSON", "Omar Haddad")
    assert index._part_patterns() is not compiled                 # a new name: made again
    assert [text[s:e] for s, e, _ in first] == ["Gonzalez", "Lee", "Maria", "Lee"]


def test_d58_marking_or_deciding_a_single_word_makes_no_new_name_index():
    eng, doc = engine(), make_doc(LINES)
    result = eng.process_document(doc)
    index = eng._jobs[doc.job_id].name_index[1]
    unit = doc.units[5]
    start = unit.text.index("weekly")
    marked = eng.add_findings(doc, result, [(unit.unit_id, start, start + 6)], "PERSON")
    assert eng._jobs[doc.job_id].name_index[1] is index
    assert any(f.status == "added_by_user" for f in marked.findings)
    eng.add_findings(doc, marked, [(doc.units[0].unit_id, 9, 23)], "DOCTOR")              # a full name in another role
    assert eng._jobs[doc.job_id].name_index[1] is not index


def test_d58_no_name_of_a_closed_file_stays_in_memory():
    from deid import names
    eng, doc = engine(), make_doc([*LINES, "Seen by Dr. Maira Gonzales and Dr. Omar Haddad."])
    eng.process_document(doc)
    assert names._translit.cache_info().currsize
    eng.forget(doc.job_id)
    assert names._translit.cache_info().currsize == names._edits.cache_info().currsize == 0


def test_d58_every_code_of_a_pass_is_asked_for_in_one_transaction():
    from contextlib import contextmanager

    class Vault(InMemoryTokenVault):
        open, batches, outside = False, 0, 0

        @contextmanager
        def batch(self):
            self.open, self.batches = True, self.batches + 1
            yield
            self.open = False

        def token_for(self, *a, **k):
            self.outside += not self.open
            return super().token_for(*a, **k)

    vault = Vault()
    eng = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    eng.process_document(make_doc(["Patient: Maria Gonzalez  MRN: 4482913"] * 40))
    assert (vault.batches, vault.outside) == (1, 0)
