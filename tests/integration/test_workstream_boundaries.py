"""Integration tests across workstream boundaries. Synthetic data only.

The engine side is the real deid PrivacyEngine (M1); the document side is the real adapters and
writers from documents/ (M2). Only this folder and app/engine may use both.
"""

import pytest

from contracts import CATEGORIES, CanonicalDocument, DocumentResult, GateState, PrivacyEngine, TokenVault
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault, SqlCipherVault
from deid.vault.tokens import TOKEN_RE
from documents import CsvAdapter, DocumentWriter, DocxAdapter, PdfAdapter, TxtAdapter, collect_hidden
from tests.fixtures.synthetic import generate

SYNTHETIC = [
    "Patient: Maria Gonzalez  MRN: 4482913",
    "DOB: 03/14/1961  Phone: (419) 555-0182",
    "Assessment: seropositive RA; methotrexate 15 mg weekly.",
]
SEEDED = ["4482913", "03/14/1961", "(419) 555-0182"]


def reference_txt_adapter(text: str, job_id: str) -> CanonicalDocument:
    return TxtAdapter().read(text.encode("utf-8"), job_id)


def reference_engine(doc: CanonicalDocument, vault: TokenVault | None = None) -> DocumentResult:
    """The real engine with the rules detector only, so no model files are needed."""
    engine = ClinicPrivacyEngine(vault=vault or InMemoryTokenVault(), engines=("rules",), verify_engines=())
    assert isinstance(engine, PrivacyEngine)
    return engine.process_document(doc)


def test_adapter_output_satisfies_contract():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-1")
    assert doc.validate() == []


def test_engine_findings_stay_inside_their_units():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-2")
    result = reference_engine(doc)
    units = {u.unit_id: u for u in doc.units}
    assert result.findings, "expected the rules engine to find the seeded identifiers"
    for f in result.findings:
        assert f.category in CATEGORIES
        assert 0 <= f.start < f.end <= len(units[f.unit_id].text)


def test_redacted_units_carry_no_seeded_identifier():
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-3")
    result = reference_engine(doc)
    assert set(result.redacted_units) == {u.unit_id for u in doc.units}
    joined = "\n".join(result.redacted_units.values())
    for value in SEEDED:
        assert value not in joined
    assert "methotrexate 15 mg weekly" in joined          # clinical content preserved
    assert result.gate in {g.value for g in GateState}


def test_m1_tokens_restore_through_the_vault():
    vault = InMemoryTokenVault()
    doc = reference_txt_adapter("\n".join(SYNTHETIC), "job-int-4")
    result = reference_engine(doc, vault)
    assert result.gate == GateState.PASS.value
    restored, count, unknown = vault.restore("\n".join(result.redacted_units.values()))
    assert "Maria Gonzalez" in restored and "4482913" in restored and "(419) 555-0182" in restored
    assert count >= 3 and unknown == []


# -- M2: every synthetic fixture through the real adapter, engine and writer -------------------------
FIXTURES = [
    (generate.txt_note, TxtAdapter, ("md", "txt")),
    (generate.txt_cp1252, TxtAdapter, ("md", "txt")),
    (generate.csv_table, CsvAdapter, ("csv",)),
    (generate.docx_note, DocxAdapter, ("md", "txt")),
    (generate.pdf_note, PdfAdapter, ("md", "txt")),
    (generate.pdf_scan_with_text_layer, PdfAdapter, ("md", "txt")),
]


@pytest.mark.parametrize("make, adapter, formats", FIXTURES, ids=lambda value: getattr(value, "__name__", None))
def test_m2_seeded_identifiers_are_read_detected_and_absent_from_every_export(make, adapter, formats):
    fixture = make()
    doc = adapter().read(fixture.data, "job-m2")
    assert doc.validate() == [] and doc.unsupported == []
    for value in fixture.values():
        assert any(value in u.text for u in doc.units)
    result = reference_engine(doc)
    assert result.gate == GateState.PASS.value, result.gate_reasons
    redacted = TOKEN_RE.sub("", "\n".join(result.redacted_units.values()))     # hidden units included
    for value in fixture.values():
        assert value not in redacted
    for fmt in formats:
        exported = DocumentWriter().write(doc, result, fmt)
        text = TOKEN_RE.sub("", exported.decode("utf-8"))
        for value in fixture.values():
            assert value not in text
        engine = ClinicPrivacyEngine(vault=InMemoryTokenVault(), engines=("rules",), verify_engines=())
        assert engine.rescan_export(exported) == []                             # R5.4: export is clean as written


def test_m2_hidden_word_content_is_detected_but_not_exported():
    fixture = generate.docx_note()
    doc = DocxAdapter().read(fixture.data, "job-m2-hidden")
    result = reference_engine(doc)
    hidden_ids = {u.unit_id for u in collect_hidden(doc)}
    assert {f.unit_id for f in result.findings} & hidden_ids
    exported = DocumentWriter().write(doc, result, "md").decode("utf-8")
    for unit_id in hidden_ids:
        for token in TOKEN_RE.finditer(result.redacted_units[unit_id]):
            visible = any(token.group(0) in result.redacted_units[u.unit_id] for u in doc.units if not u.hidden)
            assert visible or token.group(0) not in exported
    assert "methotrexate 15 mg weekly" in exported


def test_m2_unreadable_content_blocks_release():
    doc = DocxAdapter().read(generate.docx_with_embedded_object().data, "job-m2-block")
    result = reference_engine(doc)
    assert result.gate == GateState.BLOCK.value and result.gate_reasons.get("unsupported_content") == 1
    result = reference_engine(DocxAdapter().read(b"not a word file", "job-m2-block-2"))
    assert result.gate == GateState.BLOCK.value


@pytest.mark.parametrize("make", [generate.pdf_scanned, generate.pdf_outlined_text], ids=lambda make: make.__name__)
def test_m2_scanned_pdf_pages_block_release_without_text_recognition(make, monkeypatch):
    from documents import ocr

    monkeypatch.setattr(ocr, "available", lambda: False)
    result = reference_engine(PdfAdapter().read(make().data, "job-m2-scan"))
    assert result.gate == GateState.BLOCK.value and result.gate_reasons.get("unsupported_content") == 1


# -- M3: the encrypted vault behind the real engine ---------------------------------------------------
def test_m3_tokens_issued_by_the_engine_restore_from_the_encrypted_vault_after_reopening(tmp_path):
    import secrets

    key, path = secrets.token_bytes(32), tmp_path / "clinic.vault"
    fixture = generate.docx_note()
    with SqlCipherVault.create(path, key, retention_days=30) as vault:
        doc = DocxAdapter().read(fixture.data, "job-m3")
        result = reference_engine(doc, vault)
        assert result.gate == GateState.PASS.value
        exported = DocumentWriter().write(doc, result, "md").decode("utf-8")
        again = reference_engine(DocxAdapter().read(fixture.data, "job-m3-b"), vault)
        assert TOKEN_RE.findall(again.redacted_units["u000002"]) == TOKEN_RE.findall(result.redacted_units["u000002"])
    raw = path.read_bytes()
    for value in fixture.values():
        assert value.encode() not in raw                                    # SEC-4: nothing readable on disk
    with SqlCipherVault.open(path, key) as vault:
        restored, count, unknown = vault.restore(exported)
        assert unknown == [] and count == len(TOKEN_RE.findall(exported))
        for value in ("Maria Gonzalez", "4482913", "(419) 555-0182", "m.gonzalez@example.org"):
            assert value in restored
