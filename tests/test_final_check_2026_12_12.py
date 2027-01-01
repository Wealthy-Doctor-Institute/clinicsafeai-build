"""R5.4 with D-25: the final check permits text the reviewer approved and still stops anything else.

A Safe Harbor reviewer approves the version to share. The download is that text laid out again, so
its words can sit beside different neighbours (a code where a city was, a line joined to the next).
A detector that reads the approved words differently in the new context is no leak: stopping the
save there loops for ever, because no review item can be made for text already decided. Synthetic text.
"""

import re

import pytest

from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from tests.test_engine import make_doc


@pytest.fixture
def engine():
    return ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())


def verifier_reads(engine, monkeypatch, values):
    """A second check that reports each value wherever it appears, whatever the context."""
    def residual(text, protected):
        out = []
        for value, entity in values.items():
            for m in re.finditer(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
                if not any(s <= m.start() < e for s, e in protected):
                    out.append({"start": m.start(), "end": m.end(), "entity": entity, "score": 0.9,
                                "engine": "openmed"})
        return out
    monkeypatch.setattr(engine._deid, "residual", residual)


def test_r5_4_approved_words_in_a_new_context_do_not_stop_the_download(engine, monkeypatch):
    lines = ["Patient: Jordan Lee", "Flight Toronto (YYZ) to Helsinki (HEL)", "Economy / Coach (V)"]
    result = engine.process_document(make_doc(lines))
    assert "YYZ" in result.redacted_units["u0001"] and "Jordan" not in result.redacted_units["u0000"]
    verifier_reads(engine, monkeypatch, {"YYZ": "CITY", "HEL": "CITY", "Economy / Coach": "ORGANIZATION"})
    download = "\r\n".join(result.redacted_units.values()).replace("(YYZ)", "( YYZ)")
    assert engine.rescan_export(download.encode(), result) == []


def test_r5_4_a_line_break_in_the_download_does_not_make_approved_words_new(engine, monkeypatch):
    result = engine.process_document(make_doc(["Economy / Coach (V) booked"]))
    verifier_reads(engine, monkeypatch, {"Economy /\r\nCoach": "ORGANIZATION"})
    assert engine.rescan_export(b"Economy /\r\nCoach (V) booked", result) == []


def test_r5_4_text_that_is_not_in_the_approved_version_still_stops_the_download(engine, monkeypatch):
    result = engine.process_document(make_doc(["Patient: Jordan Lee", "Seen in clinic."]))
    verifier_reads(engine, monkeypatch, {"Jordan Lee": "PERSON", "Dana Whitfield": "PERSON"})
    download = "\r\n".join(result.redacted_units.values())
    # The replaced name leaking back, and a name that was never in the file, both stop the save.
    assert engine.rescan_export((download + "\r\nJordan Lee").encode(), result)
    assert engine.rescan_export((download + "\r\nDana Whitfield").encode(), result)


def test_r5_4_text_only_in_hidden_content_is_not_approved(engine, monkeypatch):
    from contracts import ContentUnit, Locator
    doc = make_doc(["Seen in clinic."])
    doc.units.append(ContentUnit("h0000", "Author Casey Morgan", Locator("docx_part", part="docProps/core.xml"),
                                 hidden=True))
    result = engine.process_document(doc)
    verifier_reads(engine, monkeypatch, {"Casey Morgan": "PERSON"})
    assert engine.rescan_export(b"Seen in clinic.\r\nCasey Morgan", result)


def test_r5_4_words_found_in_the_laid_out_download_become_items_with_their_reason(engine, monkeypatch):
    """The receipt pattern: spaced differently and run over a line in the download, still found in
    the file and asked about (D-51), never left as a stop with nothing to decide."""
    lines = ["Flight Toronto (YYZ) to Helsinki", "Economy / Coach (V)", "Seat Economy / Coach"]
    doc = make_doc(lines)
    result = engine.process_document(doc)
    verifier_reads(engine, monkeypatch, {"YYZ": "CITY", "Economy /\nCoach": "ORGANIZATION"})       # it reads one kind of line end
    download = "\r\n".join(result.redacted_units.values()).replace("(YYZ)", "( YYZ)").replace(
        "Economy / Coach (V)", "Economy /\r\nCoach (V)")
    hits = engine.rescan_export(download.encode(), result, permit_approved=False)
    assert {h.category for h in hits} == {"CITY", "ORGANIZATION"}
    text = download
    asked = engine.review_export_hits(doc, result, [(text[h.start:h.end], h) for h in hits])
    items = [f for f in asked.findings if f.review_reason == "download_check"]
    found = {lines[int(f.unit_id[1:])][f.start:f.end] for f in items}
    assert found == {"YYZ", "Economy / Coach"} and all(f.status == "review" for f in items)
    assert asked.gate == "REVIEW"
    # Decided, the same download no longer asks anything.
    for f in items:
        asked = engine.apply_decision(asked, f.finding_id, "remove")
    rewritten = "\r\n".join(asked.redacted_units.values())
    assert engine.rescan_export(rewritten.encode(), asked, permit_approved=False) == []


def test_r5_4_an_item_left_as_written_that_the_download_reads_as_another_type_is_asked(engine, monkeypatch):
    """A state is left as written (Safe Harbor); the download check reads the same word as a city.
    The item becomes a question with the new type, before approval; the reviewer's answer stands."""
    from tests.test_technical_context import report
    report(monkeypatch, {"Ohio": "STATE"})          # the first check types it as a state
    lines = ["Lives in Ohio with family."]
    doc = make_doc(lines)
    result = engine.process_document(doc)
    state = next(f for f in result.findings if f.category == "STATE")
    assert state.status == "auto" and "Ohio" in result.redacted_units["u0000"]
    verifier_reads(engine, monkeypatch, {"Ohio": "CITY"})
    download = "\r\n".join(result.redacted_units.values())
    hits = engine.rescan_export(download.encode(), result, permit_approved=False)
    asked = engine.review_export_hits(doc, result, [(download[h.start:h.end], h) for h in hits])
    item = next(f for f in asked.findings if f.finding_id == state.finding_id)
    assert (item.status, item.category, item.review_reason) == ("review", "CITY", "download_check")
    assert "Ohio" not in asked.redacted_units["u0000"] and asked.gate == "REVIEW"
    kept = engine.apply_decision(asked, item.finding_id, "keep")
    assert engine.rescan_export("\r\n".join(kept.redacted_units.values()).encode(), kept,
                                permit_approved=False) == []
