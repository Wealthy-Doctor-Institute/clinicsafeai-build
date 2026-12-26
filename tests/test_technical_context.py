"""R2.4, R5.4: technical language in otherwise identifying documents. Synthetic text only."""

import re

import pytest
from presidio_analyzer import RecognizerResult

from deid import pipeline
from deid.engine import ClinicPrivacyEngine
from tests.test_engine import make_doc


@pytest.fixture
def engine():
    return ClinicPrivacyEngine(engines=("rules",), verify_engines=())


def test_school_facility_keeps_its_mask_without_becoming_a_hospital(engine, monkeypatch):
    report(monkeypatch, {"Maple Elementary": "HOSPITAL", "River High School": "LOCATION"})
    result = engine.process_document(make_doc(["Attends Maple Elementary.", "Attends River High School."]))
    assert all("[ORGANIZATION-" in line for line in result.redacted_units.values())
    assert pipeline.retype("HOSPITAL", "Valley Children's Hospital") == "HOSPITAL"


def test_interactive_child_sample_has_school_age_dates(monkeypatch):
    from datetime import datetime

    from app.engine import testlab

    monkeypatch.setattr(testlab.secrets, "choice", lambda notes: next(n for n in notes if "WELL CHILD VISIT" in n.text))
    note = testlab.sample_text("holdout")
    dob, seen = note.splitlines()[1].split("DOB ")[1].split(", seen ")
    age = (datetime.strptime(seen, "%m-%d-%Y") - datetime.strptime(dob, "%B %d, %Y")).days / 365.25
    assert 5 <= age <= 11


def test_labelled_identity_and_household_role_override_weak_types(engine, monkeypatch):
    report(monkeypatch, {"83720194X": "LICENSE", "Alba Martin": "DOCTOR"})
    result = engine.process_document(make_doc(["DNI: 83720194X", "Household caregiver: Alba Martin"]))
    assert [f.category for f in result.findings] == ["ID", "PERSON"]
    assert all(word not in line for line in result.redacted_units.values() for word in ("83720194X", "Alba"))


def report(monkeypatch, guesses):
    """Reproduce model spans at both stages without loading the optional models."""
    real = pipeline.raw_results

    def raw(analyzer, text):
        out = list(real(analyzer, text))
        for value, category in guesses.items():
            for m in re.finditer(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
                out.append(RecognizerResult(category, *m.span(), 0.88, recognition_metadata={"engine": "gliner2"}))
        return out

    monkeypatch.setattr(pipeline, "raw_results", raw)


def test_r2_4_metrics_and_skills_are_preserved_in_both_passes(engine, monkeypatch):
    report(monkeypatch, {
        "33.4": "DATE", "3.6": "DATE", "Claude": "PERSON", "Python": "ORGANIZATION", "Rust": "ORGANIZATION",
        "GitHub": "ORGANIZATION", "CI": "ORGANIZATION", "Bedrock": "CITY", "MLflow": "ORGANIZATION",
        "BigQuery": "ORGANIZATION", "Polars": "ORGANIZATION", "Remote": "CITY", "United": "LOCATION",
        "AWS": "ORGANIZATION", "REST APIs": "ORGANIZATION", "PyTorch": "ORGANIZATION",
        "GitHub Actions": "ORGANIZATION", "NetSuite": "ORGANIZATION", "OpenAI": "ORGANIZATION",
        "RAG pipeline": "ORGANIZATION", "CS + Finance": "ORGANIZATION",
    })
    lines = [
        "Latency p90 fell from 33.4 s to 3.6 s.", "The p95 latency was 270 ms.",
        "Automated checks for Claude Code and set up CI for releases.",
        "Skills: Python, Rust, REST APIs, PyTorch (CUDA), GitHub Actions, AWS (Bedrock, S3), Spark, MLflow",
        "Ran BigQuery queries using Polars.", "Remote, United States",
        "Moved NetSuite pulls to a RAG pipeline.", "Used a GitHub Actions release pipeline with the OpenAI API.",
        "Bachelor of Science (CS + Finance)", "Processed 2.4M rows with Polars and trained a model.",
    ]
    result = engine.process_document(make_doc(lines))
    assert not result.findings
    assert engine.rescan_export("\r\n".join(lines).encode(), result) == []
    # A PDF may wrap right before a tool name or include a token from an earlier replacement.
    assert engine.rescan_export(b"[ORGANIZATION-FT30VA] (Spark,\r\nMLflow), Git") == []


def test_r2_4_the_same_words_can_identify_people_or_employers(engine, monkeypatch):
    report(monkeypatch, {"Claude": "PERSON", "Rust": "PERSON", "GitHub": "ORGANIZATION",
                         "p90": "LICENSE", "S3": "LICENSE", "Bedrock": "CITY", "3.6": "DATE"})
    lines = ["Dr. Claude arrived.", "Patient: Rust", "Works at GitHub, Python team.",
             "License: p90", "License: S3", "Lives in Bedrock, NY.", "DOB: 3.6.2001", "MRN: 12345678"]
    result = engine.process_document(make_doc(lines))
    for i, (line, value) in enumerate(zip(lines, ("Claude", "Rust", "GitHub", "p90", "S3", "Bedrock", "3.6", "12345678"))):
        without_codes = re.sub(r"\[[A-Z_]+-[A-Z0-9]+\]", "", result.redacted_units[f"u{i:04d}"])      # a random code may hold "S3"
        assert value not in without_codes
        assert engine.rescan_export(line.encode(), result), line


def test_r2_4_a_university_and_a_city_of_the_same_name(engine, monkeypatch):
    report(monkeypatch, {"Brighton": "CITY"})
    text = "University of Brighton\nBrighton, MA"
    result = engine.process_document(make_doc([text]))
    assert [(text[f.start:f.end], f.category) for f in result.findings if "Brighton" in text[f.start:f.end]] == [
        ("University of Brighton", "ORGANIZATION"), ("Brighton", "CITY"),
    ]


def test_r2_4_possible_identifying_project_and_award_names_are_reviewed(engine, monkeypatch):
    report(monkeypatch, {"SkySample": "ORGANIZATION", "Delta Hacks 2024": "ORGANIZATION"})
    lines = ["SkySample: Forecasting tool\nPython, Rust, SQL", "Awards: Delta Hacks 2024 (Finalist)",
             "CloudCurve: Graph builder\nRust, Python, SQL"]
    result = engine.process_document(make_doc(lines))
    assert [(f.category, f.status) for f in result.findings] == [("ID", "review")] * 3
    assert "SkySample" not in result.redacted_units["u0000"]
    assert "Delta Hacks" not in result.redacted_units["u0001"]
    assert "CloudCurve" not in result.redacted_units["u0002"]


def test_r2_4_team_and_employer_on_separate_lines(engine, monkeypatch):
    report(monkeypatch, {"Cloud Research & Development\nExample Systems": "ORGANIZATION"})
    text = "Software Engineer, Cloud Research & Development\nExample Systems"
    result = engine.process_document(make_doc([text]))
    assert [(text[f.start:f.end], f.category, f.status) for f in result.findings] == [
        ("Cloud Research & Development", "ID", "review"), ("Example Systems", "ORGANIZATION", "auto"),
    ]
    assert "Example Systems" not in result.redacted_units["u0000"]
