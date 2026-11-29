"""ClinicPrivacyEngine over canonical documents (R4.3-R4.6, R2.6, R2.7, R3.3, R3.7, R5.4). Synthetic data only."""

import copy
import hashlib
import re

import pytest

from contracts import CATEGORIES, CanonicalDocument, ContentUnit, Locator, PrivacyEngine
from deid import __version__
from deid.engine import ClinicPrivacyEngine
from deid.recognizers import _STATE_ABBR
from deid.vault import InMemoryTokenVault
from deid.vault.tokens import TOKEN_RE

LINES = [
    "Patient: Maria Gonzalez  MRN: 4482913",
    "DOB: 03/14/1961  Phone: (419) 555-0182",
    "Assessment: seropositive RA; methotrexate 15 mg weekly.",
    "Next visit. Patient: Maria Gonzalez  Date: 11/20/2026",
]
SEEDED = ["Maria Gonzalez", "4482913", "03/14/1961", "(419) 555-0182", "11/20"]


def make_doc(lines, job_id="job-1", **kw):
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    return CanonicalDocument(job_id, "txt", hashlib.sha256("\n".join(lines).encode()).hexdigest(), units, **kw)


@pytest.fixture()
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def joined(result):
    return "\n".join(result.redacted_units.values())


def test_engine_satisfies_the_contract_protocol(engine):
    assert isinstance(engine, PrivacyEngine)


def test_r4_3_document_is_processed_per_unit_with_offsets_inside_units(engine):
    doc = make_doc(LINES)
    result = engine.process_document(doc)
    units = {u.unit_id: u.text for u in doc.units}
    assert set(result.redacted_units) == set(units)
    for value in SEEDED:
        assert value not in joined(result)
    assert "methotrexate 15 mg weekly" in joined(result)
    assert result.gate == "PASS" and result.gate_reasons == {} and result.engine_version == __version__
    assert len({f.finding_id for f in result.findings}) == len(result.findings)
    for f in result.findings:
        assert f.category in CATEGORIES and 0 <= f.start < f.end <= len(units[f.unit_id])
        assert f.detectors == ["rules"] and 0 < f.score <= 1 and f.status == "auto"      # R4.4 provenance
    mrn = next(f for f in result.findings if f.category == "MRN")
    assert units[mrn.unit_id][mrn.start:mrn.end] == "4482913" and TOKEN_RE.fullmatch(mrn.replacement)
    names = [f.replacement for f in result.findings if f.category == "PATIENT"]
    assert len(names) == 2 and len(set(names)) == 1          # same patient in two units, one token


def test_offsets_refer_to_the_original_unit_text_when_invisible_characters_are_removed(engine):
    text = "Patient: Maria​ Gonzalez  MRN: 4482913"
    result = engine.process_document(make_doc([text]))
    mrn = next(f for f in result.findings if f.category == "MRN")
    assert text[mrn.start:mrn.end] == "4482913"
    assert "Gonzalez" not in joined(result)


def test_r3_7_unsupported_content_blocks(engine):
    result = engine.process_document(make_doc(LINES, unsupported=["An embedded file could not be read"]))
    assert result.gate == "BLOCK" and result.gate_reasons == {"unsupported_content": 1}


def test_r4_5_detector_failure_blocks_and_releases_no_text(engine, monkeypatch):
    def boom(text):
        raise RuntimeError("Recognizer failed")
    monkeypatch.setattr(engine._deid, "detect_with_review", boom)
    result = engine.process_document(make_doc(LINES))
    assert result.gate == "BLOCK" and result.gate_reasons == {"detector_error": len(LINES)}
    assert set(result.redacted_units.values()) == {""} and result.findings == []


def test_r4_6_timeout_blocks(monkeypatch):
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=(), timeout_s=0)
    result = engine.process_document(make_doc(LINES))
    assert result.gate == "BLOCK" and result.gate_reasons == {"timeout": 1}
    assert set(result.redacted_units.values()) == {""}


def test_sec6_age_over_89_in_one_unit_withholds_years_in_every_unit(engine):
    result = engine.process_document(make_doc(["Seen on 03/02/2026 for follow-up.", "He is a 93-year-old man."]))
    assert result.redacted_units["u0000"] == "Seen on [DATE] for follow-up."
    assert "90+" in result.redacted_units["u0001"]


REVIEW_LINE = "Spoke with her daughter alicia who manages meds."


def test_r2_6_review_item_is_hidden_until_the_reviewer_decides(engine):
    doc = make_doc([REVIEW_LINE, LINES[0]])
    result = engine.process_document(doc)
    item = next(f for f in result.findings if f.status == "review")
    assert item.review_reason == "lowercase_name" and REVIEW_LINE[item.start:item.end] == "alicia"
    assert result.gate == "REVIEW" and result.gate_reasons == {"lowercase_name": 1}
    assert "alicia" not in joined(result) and f"[{item.category}]" in result.redacted_units["u0000"]

    before = copy.deepcopy(result)
    kept = engine.apply_decision(result, item.finding_id, "keep")
    assert result == before                                   # the input result is not changed
    assert kept.gate == "PASS" and kept.redacted_units["u0000"] == REVIEW_LINE
    assert next(f for f in kept.findings if f.finding_id == item.finding_id).status == "kept_by_user"

    removed = engine.apply_decision(kept, item.finding_id, "remove")
    done = next(f for f in removed.findings if f.finding_id == item.finding_id)
    assert done.status == "removed_by_user" and TOKEN_RE.fullmatch(done.replacement)
    assert removed.gate == "PASS" and "alicia" not in joined(removed) and done.replacement in joined(removed)
    assert removed.redacted_units["u0001"] == result.redacted_units["u0001"]


def test_r2_6_verifier_finding_becomes_a_review_item_with_original_offsets(engine, monkeypatch):
    line = "Patient: Maria Gonzalez can be reached on (419) 555-0182 after 5 pm."
    detect = engine._deid.detect_with_review
    # Detection misses the phone number; the scan of the redacted text must catch it.
    monkeypatch.setattr(engine._deid, "detect_with_review",
                        lambda text: ([s for s in detect(text)[0] if s.entity != "PHONE"], []))
    result = engine.process_document(make_doc([line]))
    item = next(f for f in result.findings if f.status == "review")
    assert item.review_reason == "verifier" and item.category == "PHONE"
    assert line[item.start:item.end] == "(419) 555-0182"
    assert result.gate == "REVIEW" and result.gate_reasons == {"verifier": 1}
    assert "555-0182" not in joined(result) and "[PHONE]" in joined(result)
    # Keeping it is final (D-25): it leaves the list, shows as written and is not reported again.
    kept = engine.apply_decision(result, item.finding_id, "keep")
    again = next(f for f in kept.findings if f.finding_id == item.finding_id)
    assert again.status == "kept_by_user"
    assert "555-0182" in joined(kept) and "Maria" not in joined(kept)
    assert kept.gate == "PASS" and len(kept.findings) == len(result.findings)     # not reported twice


def test_d41_an_automatic_replacement_can_be_shown_as_written_and_hidden_again(engine):
    """D-41: the reviewer can put back a word replaced automatically ("insurance", a pet's name),
    as for a review item (D-25), and hide it again. Only that word changes."""
    result = engine.process_document(make_doc([REVIEW_LINE, LINES[0]]))
    auto = next(f for f in result.findings if f.status == "auto")
    word = [REVIEW_LINE, LINES[0]][int(auto.unit_id[1:])][auto.start:auto.end]
    others = [f.replacement for f in result.findings if f.status == "auto" and f.finding_id != auto.finding_id]
    assert word not in joined(result)

    shown = engine.apply_decision(result, auto.finding_id, "keep")
    assert next(f for f in shown.findings if f.finding_id == auto.finding_id).status == "kept_by_user"
    assert word in joined(shown)
    assert all(r in joined(shown) for r in others)                      # every other replacement stays

    hidden = engine.apply_decision(shown, auto.finding_id, "remove")
    assert next(f for f in hidden.findings if f.finding_id == auto.finding_id).status == "removed_by_user"
    assert word not in joined(hidden)


def test_decisions_are_limited_to_known_actions_and_findings(engine):
    result = engine.process_document(make_doc([REVIEW_LINE, LINES[0]]))
    item = next(f for f in result.findings if f.status == "review")
    with pytest.raises(ValueError):
        engine.apply_decision(result, item.finding_id, "delete")
    with pytest.raises(ValueError):
        engine.apply_decision(result, "no-such-finding", "keep")


def test_r2_7_reviewer_adds_missed_text(engine):
    line = "Lives next to the old Brightwater cannery."
    doc = make_doc([line, LINES[1]])
    result = engine.process_document(doc)
    assert "Brightwater" in joined(result)
    start = line.index("Brightwater")
    added = engine.add_finding(doc, result, "u0000", start, start + len("Brightwater"), "LOCATION")
    new = next(f for f in added.findings if f.status == "added_by_user")
    assert (new.start, new.end, new.category) == (start, start + len("Brightwater"), "LOCATION")
    assert TOKEN_RE.fullmatch(new.replacement) and new.finding_id not in {f.finding_id for f in result.findings}
    assert "Brightwater" not in joined(added) and added.gate == "PASS"
    for bad in ((5, 5), (-1, 4), (0, len(line) + 1)):
        with pytest.raises(ValueError):
            engine.add_finding(doc, result, "u0000", *bad, "LOCATION")
    with pytest.raises(ValueError):
        engine.add_finding(doc, result, "u0000", 0, 4, "NOT_A_CATEGORY")
    with pytest.raises(ValueError):
        engine.add_finding(doc, result, "no-such-unit", 0, 4, "LOCATION")


def test_r3_3_schema_rule_classifies_the_whole_cell(engine):
    units = [ContentUnit("u0000", "Gonzalez", Locator("csv_cell", row=1, col=0), column_category="PATIENT"),
             ContentUnit("u0001", " 1961-03-14 ", Locator("csv_cell", row=1, col=1), column_category="DATE"),
             ContentUnit("u0002", "", Locator("csv_cell", row=1, col=2), column_category="PHONE")]
    result = engine.process_document(CanonicalDocument("job-csv", "csv", "0" * 64, units))
    cell = result.findings[0]
    assert (cell.start, cell.end, cell.category, cell.detectors) == (0, 8, "PATIENT", ["schema"])
    assert TOKEN_RE.fullmatch(result.redacted_units["u0000"])
    assert result.redacted_units["u0001"] == " 1961 " and result.redacted_units["u0002"] == ""
    assert result.gate == "PASS"


def test_r5_4_export_rescan_finds_leftover_identifiers(engine):
    result = engine.process_document(make_doc(LINES))
    clean = ("# Note\n\n" + joined(result)).encode("utf-8")
    assert engine.rescan_export(clean) == []
    leaked = clean + b"\nCall (419) 555-0182 with results.\n"
    findings = engine.rescan_export(leaked)
    assert [f.category for f in findings] == ["PHONE"] and findings[0].status == "review"
    text = leaked.decode("utf-8")
    assert text[findings[0].start:findings[0].end] == "(419) 555-0182"
    with pytest.raises(ValueError):
        engine.rescan_export(b"\xff\xfe not utf-8")


def test_forget_drops_the_job(engine):
    doc = make_doc([REVIEW_LINE])
    result = engine.process_document(doc)
    engine.forget(doc.job_id)
    with pytest.raises(ValueError):
        engine.apply_decision(result, result.findings[0].finding_id, "keep")


# -- found with the models in the end-to-end test of patients.csv (R3.3, R5.4, Safe Harbor (C)) --------
def _csv_doc():
    from contracts import CanonicalDocument, ContentUnit, Locator
    rows = [["MRN", "Name", "Email", "Member ID", "Visit year"], ["4482913", "Maria Gonzalez", "m@example.org", "XKP884213907", "1961"]]
    units = [ContentUnit(f"r{r}c{c}", text, Locator("csv_cell", row=r, col=c))
             for r, row in enumerate(rows) for c, text in enumerate(row)]
    return CanonicalDocument("job-csv", "csv", "0" * 64, units)


def test_r3_3_a_csv_header_row_of_column_labels_is_never_replaced(monkeypatch):
    from deid.pipeline import Span
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    real = engine._deid.detect_with_review

    def eager(text):                          # a model that tags every word, header labels included
        spans, review = real(text)
        if text in ("Email", "Name"):
            spans = [Span(0, len(text), "EMAIL" if text == "Email" else "PATIENT", 0.9, {"gliner2"}, {"gliner2": 0.9})]
        if text == "Member ID":
            review = [{"kind": "near_miss", "entity": "HEALTH_PLAN", "start": 0, "end": 9, "score": 0.2,
                       "sources": ["gliner2"]}]
        return spans, review

    monkeypatch.setattr(engine._deid, "detect_with_review", eager)
    result = engine.process_document(_csv_doc())
    header = {f"r0c{c}" for c in range(5)}
    assert not [f for f in result.findings if f.unit_id in header]
    assert [result.redacted_units[u] for u in sorted(header)] == ["MRN", "Name", "Email", "Member ID", "Visit year"]


def test_a_header_cell_that_is_not_a_column_label_is_still_checked(monkeypatch):
    from contracts import CanonicalDocument, ContentUnit, Locator
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    units = [ContentUnit("r0c0", "Patient: Maria Gonzalez", Locator("csv_cell", row=0, col=0))]
    result = engine.process_document(CanonicalDocument("job-h", "csv", "0" * 64, units))
    assert "Maria" not in result.redacted_units["r0c0"]


def test_r5_4_rescan_allows_the_safe_harbor_zip3_and_90_plus(monkeypatch):
    """Found with the models: OpenMed tagged "087" of "VT 087**" as a ZIP (or a vehicle number) in
    13 of 40 synthetic downloads, so a correctly reviewed file could never be saved. The three-digit
    ZIP the rule leaves, and "90+", are permitted (Safe Harbor B and C); anything else is still found."""
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    text = ("[CITY-5T3NFQ], VT 087**\n[CITY-B99GC1], IA 824**\nRestricted area 000**\n"
            "Age 90+\nRoom 412\nOld form 036**\nCode 5519**7\n")

    def residual(t, protected):               # a verifier that tags every 2-3 digit number, as OpenMed did
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "VEHICLE" if m.group() == "824" else "ZIP",
                 "score": 0.41, "engine": "openmed"} for m in re.finditer(r"\d{2,4}\+?", t)
                if not any(a <= m.start() < b for a, b in protected)]     # tokens are protected

    monkeypatch.setattr(engine._deid, "residual", residual)
    found = [text[f.start:f.end] for f in engine.rescan_export(text.encode())]
    assert found == ["412", "036", "5519"]


def test_r5_4_rescan_allows_a_state_after_an_address_token(monkeypatch):
    """Found with the models: OpenMed tagged the state in "[CITY-JAW0M4], AL" as a person. A state
    kept after an address token is permitted; the same letters elsewhere (initials) are still found."""
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    text = "[CITY-JAW0M4], AL [PHONE-2VVVP6]\n[CITY-5T3NFQ], VT 087**\nSeen by AL today.\nZZ 123\n"

    def residual(t, protected):               # a verifier that tags every two-capital word as a person
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "PERSON", "score": 0.52, "engine": "openmed"}
                for m in re.finditer(r"\b[A-Z]{2}\b", t) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(engine._deid, "residual", residual)
    found = [(text[f.start:f.end], f.start) for f in engine.rescan_export(text.encode())]
    assert found == [("AL", text.index("Seen by AL") + 8), ("ZZ", text.index("ZZ"))]


def test_r5_4_rescan_allows_a_field_label_before_a_token(monkeypatch):
    """Found with the models: OpenMed tagged "MRN" in "MRN [MRN-QXV8ZA]" as an ID number. A field label
    right before a code is not an identifier; a label before an unreplaced value is still found."""
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    text = "(DOB 1941, MRN [MRN-QXV8ZA]) Phone: [PHONE-2VVVP6]\nMRN 4482913\nMRN\n"

    def residual(t, protected):               # a verifier that tags every label as an ID
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "ID", "score": 0.44, "engine": "openmed"}
                for m in re.finditer(r"\b(?:MRN|Phone)\b", t) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(engine._deid, "residual", residual)
    found = [(text[f.start:f.end], f.start) for f in engine.rescan_export(text.encode())]
    assert found == [("MRN", text.index("MRN 44")), ("MRN", text.rindex("MRN"))]


def test_r5_3_second_check_does_not_ask_about_a_field_label_before_a_code(engine, monkeypatch):
    """Found with the models: OpenMed tagged the "MRN" label in the redacted text in 9 of 80 synthetic
    notes, so the physician was asked about a label. The same rule as the download re-scan applies."""
    def residual(t, protected):               # a verifier that tags every "MRN" and every "Gout"
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "ID", "score": 0.44, "engine": "openmed"}
                for m in re.finditer(r"\b(?:MRN|Gout)\b", t) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(engine._deid, "residual", residual)
    result = engine.process_document(make_doc(["Patient: Maria Gonzalez  MRN: 4482913", "Gout flare."]))
    units = {u: t for u, t in zip(("u0000", "u0001"), ["Patient: Maria Gonzalez  MRN: 4482913", "Gout flare."])}
    asked = [units[f.unit_id][f.start:f.end] for f in result.findings if f.review_reason == "verifier"]
    assert asked == ["Gout"]


def test_r2_4_clinical_abbreviations_are_not_replaced(engine, monkeypatch):
    """Found with the models: GLiNER2 tagged "HPI" (20 of 80 synthetic notes) and "CBC" as an
    organization and replaced them, which takes clinical meaning out of the AI-ready file. Common
    clinical abbreviations and section headings are never identifiers; a real name still is."""
    from presidio_analyzer import RecognizerResult

    import deid.pipeline as pipeline
    real = pipeline.raw_results

    def with_model(analyzer, text):           # what GLiNER2 reported, on top of the rules
        out = list(real(analyzer, text))
        for word in ("HPI", "CBC", "RHEUMATOLOGY", "Lakeview Rheumatology Associates"):
            if (i := text.find(word)) >= 0:
                out.append(RecognizerResult("ORGANIZATION", i, i + len(word), 0.91,
                                            recognition_metadata={"engine": "gliner2"}))
        return out

    monkeypatch.setattr(pipeline, "raw_results", with_model)
    lines = ["RHEUMATOLOGY PROGRESS NOTE", "HPI: joint pain improving.",
             "Plan: recheck CBC in 8 weeks.", "Seen at Lakeview Rheumatology Associates."]
    result = engine.process_document(make_doc(lines))
    out = joined(result)
    assert "HPI:" in out and "recheck CBC in" in out and out.startswith("RHEUMATOLOGY PROGRESS NOTE")
    assert "Lakeview" not in out


def test_r2_4_clinical_terms_hold_no_state_or_common_name():
    from deid.taxonomy import CLINICAL_TERMS
    states = set(re.findall(r"[A-Z]{2}", _STATE_ABBR))
    assert not {t.upper() for t in CLINICAL_TERMS} & states
    assert all(t == t.strip() and t for t in CLINICAL_TERMS)
    assert {"hpi", "cbc"} <= {t.lower() for t in CLINICAL_TERMS}
    assert all(len(t) >= 3 for t in CLINICAL_TERMS), "two letters can be someone's initials"
    assert not {t.lower() for t in CLINICAL_TERMS} & {"baker", "heberden", "bouchard"}, "eponyms are surnames"


def test_r5_4_a_street_address_does_not_run_across_lines(engine):
    """Found in the end-to-end test with a synthetic referral letter: the street rule read
    "2025<blank line>Dear Dr." as a house number and a street ending in "Dr.", so the download of a
    correctly reviewed letter was stopped. An address line no longer runs across a line break."""
    assert engine.rescan_export(b"2025\n\nDear Dr. [DOCTOR-KSV0W3],\nThanks.\n") == []
    found = engine.rescan_export(b"Lives at 12 Oak Dr. now\n30824 Thomas Crest Suite 821\n")
    assert [f.category for f in found] == ["STREET", "STREET"]


def _verifier_tags(engine, monkeypatch, *words):
    """A verifier that tags the given words wherever they are not protected (as OpenMed did)."""
    def residual(t, protected):
        return [{"start": m.start(), "end": m.end(), "entity": "PERSON", "score": 0.6, "engine": "openmed"}
                for w in words for m in re.finditer(rf"\b{re.escape(w)}\b", t)
                if not any(a <= m.start() < b for a, b in protected)]
    monkeypatch.setattr(engine._deid, "residual", residual)


def test_r2_6_d25_keep_is_final_even_when_the_second_check_still_finds_it(engine, monkeypatch):
    """D-25 (replaces D-22). Keeping "Heberden" used to send it back to the list with only Remove
    offered, which read as Keep not working. The reviewer's Keep now stays, and the download
    re-scan permits the kept text, while every other identifier still blocks."""
    _verifier_tags(engine, monkeypatch, "Heberden")
    lines = ["Patient: Maria Gonzalez  MRN: 4482913", "History is notable for Heberden nodes."]
    result = engine.process_document(make_doc(lines))
    item = next(f for f in result.findings if f.review_reason == "verifier")
    assert lines[item.unit_id == "u0001"][item.start:item.end] == "Heberden"
    assert "Heberden" not in joined(result)                  # shown as a tag until decided

    kept = engine.apply_decision(result, item.finding_id, "keep")
    again = next(f for f in kept.findings if f.finding_id == item.finding_id)
    assert again.status == "kept_by_user" and again.review_reason != "final_check"
    assert kept.gate == "PASS" and kept.gate_reasons == {}
    assert "Heberden nodes" in joined(kept)

    written = joined(kept).encode()
    assert engine.rescan_export(written, kept) == []                     # the kept text is permitted
    assert [f.category for f in engine.rescan_export(written)] == ["PERSON"]   # without the result: found
    _verifier_tags(engine, monkeypatch, "Heberden", "Gonzalez")
    leaked = (joined(kept) + "\nCall Gonzalez.").encode()
    assert [f.category for f in engine.rescan_export(leaked, kept)] == ["PERSON"]   # anything else still blocks


def test_r5_4_d25_only_the_whole_kept_text_is_permitted(engine, monkeypatch):
    _verifier_tags(engine, monkeypatch, "Heberden", "Heberdenson")
    result = engine.process_document(make_doc(["History is notable for Heberden nodes."]))
    item = next(f for f in result.findings if f.review_reason == "verifier")
    kept = engine.apply_decision(result, item.finding_id, "keep")
    assert engine.rescan_export(b"Seen by Dr Heberdenson today.", kept)  # a longer word is not the kept text
    assert engine.rescan_export(b"Heberden nodes again.", kept) == []


def test_r2_6_a_kept_item_the_final_check_does_not_find_stays_kept(engine, monkeypatch):
    _verifier_tags(engine, monkeypatch, "Heberden")
    result = engine.process_document(make_doc(["History is notable for Heberden nodes."]))
    item = next(f for f in result.findings if f.review_reason == "verifier")
    _verifier_tags(engine, monkeypatch)                      # the check no longer reports it
    kept = engine.apply_decision(result, item.finding_id, "keep")
    assert next(f for f in kept.findings if f.finding_id == item.finding_id).status == "kept_by_user"
    assert kept.gate == "PASS" and "Heberden" in joined(kept)


def test_r1_2_warm_up_loads_the_checks_without_touching_the_vault():
    """The launcher loads every detector once at start-up, so the first file does not wait for the
    models. The warm-up text is fixed and synthetic, and no code is issued for it."""
    vault = InMemoryTokenVault()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    calls = []
    engine._deid.detect_with_review = lambda text: calls.append(("detect", text)) or ([], [])
    engine._deid.residual = lambda text, protected: calls.append(("check", text)) or []
    assert engine.warm_up() is None
    assert [c[0] for c in calls] == ["detect", "check"] and "Synthetic" in calls[0][1]
    assert vault.restore("[PATIENT-AAAAAA]")[1] == 0                      # nothing was issued


def test_r5_4_rescan_allows_a_bare_year_unless_it_points_to_an_age_over_89(monkeypatch):
    from datetime import date
    engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
    old = date.today().year - 95
    text = f"[MRN-H2WKR1],[PATIENT-BX7805],1961,{old},Gout\n"

    def residual(t, protected):               # a verifier that tags every 4-digit number
        import re
        return [{"start": m.start(), "end": m.end(), "entity": "ID", "score": 0.37, "engine": "openmed"}
                for m in re.finditer(r"\b\d{4}\b", t)]

    monkeypatch.setattr(engine._deid, "residual", residual)
    found = engine.rescan_export(text.encode())
    assert [text[f.start:f.end] for f in found] == [str(old)]
