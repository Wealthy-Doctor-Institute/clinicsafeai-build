"""Report routes (R6.1-R6.5; contract 0.2.0 report.pdf). Synthetic data only."""

import io
import json
import re
from pathlib import Path

import jsonschema
from pdfminer.high_level import extract_text

from .conftest import REVIEW_NOTE, SEEDED, upload

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "contracts" / "schemas" / "report.schema.json").read_text())
PDF_NAME = re.compile(r'attachment; filename="report_\d{4}-\d{2}-\d{2}_\d{4}\.pdf"')


def problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


def test_r6_summary_report_follows_the_schema_and_has_no_patient_detail(client):
    jid = upload(client, REVIEW_NOTE).json()["job_id"]
    r = client.get(f"/v1/jobs/{jid}/report")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    jsonschema.validate(body, SCHEMA)
    assert body["variant"] == "summary" and body["document"]["policy"] == "Safe Harbor candidate"
    for value in SEEDED + ["alicia", jid, "gonzalez_maria", "[PATIENT-"]:
        assert value not in r.text


def test_r6_5_policy_and_release_after_approval(client):
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    body = client.get(f"/v1/jobs/{jid}/report").json()
    assert body["document"]["policy"] == "Approved Safe Harbor candidate"
    assert body["release"]["attestation"] is True and body["release"]["approved_at"]
    assert body["release"]["reviewer"] == "local"


def test_r6_2_detailed_variant_is_phi_on_screen_only(client):
    jid = upload(client).json()["job_id"]
    r = client.get(f"/v1/jobs/{jid}/report", params={"variant": "detailed"})
    body = r.json()
    jsonschema.validate(body, SCHEMA)
    originals = {f["original"] for f in body["detailed_only"]["findings"]}
    assert "Maria Gonzalez" in originals
    assert any(f["replacement"].startswith("[PATIENT-") for f in body["detailed_only"]["findings"])
    problem(client.get(f"/v1/jobs/{jid}/report", params={"variant": "everything"}), 422, "invalid_request")
    problem(client.get("/v1/jobs/unknown/report"), 404, "job_not_found")


def test_r6_2_summary_pdf(client):
    jid = upload(client, REVIEW_NOTE).json()["job_id"]
    r = client.get(f"/v1/jobs/{jid}/report.pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert PDF_NAME.fullmatch(r.headers["content-disposition"])
    assert r.content.startswith(b"%PDF-1.4") and r.content.rstrip().endswith(b"%%EOF")
    text = extract_text(io.BytesIO(r.content))
    for part in ("Document and run", "Identified and replaced", "Accuracy evidence", "Safe Harbor checks",
                 "Release decision", "Safe Harbor candidate"):
        assert part in text, part
    for value in SEEDED + ["alicia", jid, "gonzalez_maria", "[PATIENT-"]:
        assert value not in text and value.encode() not in r.content
    for claim in ("HIPAA compliant", "de-identified", "deidentified"):
        assert claim.lower() not in text.lower()
    # Plain wording (spec 7.3): what was done to each kind of item, and who found it.
    assert "Shortened to the year" in text and "pattern rules" in text
    assert "Shortened (year" not in text


def test_pdf_names_count_up_and_never_use_the_file_name(client):
    jid = upload(client).json()["job_id"]
    first = client.get(f"/v1/jobs/{jid}/report.pdf").headers["content-disposition"]
    second = client.get(f"/v1/jobs/{jid}/report.pdf").headers["content-disposition"]
    assert first != second and "gonzalez" not in first.lower()
    problem(client.get("/v1/jobs/unknown/report.pdf"), 404, "job_not_found")


def test_report_calls_are_audited_without_patient_detail(client, capsys):
    jid = upload(client).json()["job_id"]
    capsys.readouterr()
    client.get(f"/v1/jobs/{jid}/report")
    client.get(f"/v1/jobs/{jid}/report.pdf")
    events = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert [e["event"] for e in events] == ["report", "report"]
    assert not any(v in json.dumps(events) for v in SEEDED)
