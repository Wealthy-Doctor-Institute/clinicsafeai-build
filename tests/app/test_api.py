"""Engine service API (spec section 10, contracts/api/openapi.yaml, milestone M1). Synthetic data only."""

import json
import re
from pathlib import Path

import pytest
import yaml
from starlette.routing import Route

from contracts import CONTRACT_VERSION
from deid import __version__
from deid.vault.tokens import TOKEN_RE

from .conftest import FILE_NAME, NOTE, PIN, REVIEW_NOTE, SEEDED, TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

ROOT = Path(__file__).resolve().parents[2]
JOB_KEYS = {"job_id", "state", "gate", "gate_reasons", "source_type", "unit_count", "unsupported", "warnings"}
NEUTRAL = re.compile(r'attachment; filename="deidentified_\d{4}-\d{2}-\d{2}_(\d{4})\.(md|txt|csv)"')


def problem(response, status, code):
    body = response.json()
    assert response.status_code == status, body
    assert body["code"] == code and body["message"] and set(body) <= {"code", "message", "reasons"}
    return body


def review_job(client):
    job = upload(client, REVIEW_NOTE).json()
    view = client.get(f"/v1/jobs/{job['job_id']}/view").json()
    item = next(h for u in view["units"] for h in u["highlights_original"] if h["status"] == "review")
    return job, item


# ------------------------------------------------------------------ contract coverage
def test_m1_service_routes_are_exactly_the_contract_paths(client):
    spec = yaml.safe_load((ROOT / "contracts/api/openapi.yaml").read_text())
    contract = {("/v1" + path, method.upper()) for path, item in spec["paths"].items()
                for method in item if method in ("get", "post", "put", "delete")}
    routed = {(r.path, m) for r in client.app.routes if isinstance(r, Route) for m in r.methods if m != "HEAD"}
    assert routed == contract - NOT_YET_SERVED


# In contract 0.2.0 but not served yet. Remove each entry in the pull request that adds the route.
NOT_YET_SERVED = {
    ("/v1/vault", "GET"), ("/v1/vault/setup", "POST"), ("/v1/vault/unlock", "POST"),          # M3 wiring
    ("/v1/vault/lock", "POST"), ("/v1/vault/pin", "POST"), ("/v1/vault/recover", "POST"),
    ("/v1/vault/retention", "PUT"), ("/v1/vault/patients/delete", "POST"),
    ("/v1/jobs/{job_id}/report.pdf", "GET"),                                                  # M4 report
}


# ------------------------------------------------------------------ authentication (R1.2, invariant 10)
@pytest.mark.parametrize("method,path", [
    ("GET", "/v1/health"), ("POST", "/v1/jobs"), ("GET", "/v1/jobs/x"), ("DELETE", "/v1/jobs/x"),
    ("GET", "/v1/jobs/x/view"), ("POST", "/v1/jobs/x/findings/f"), ("POST", "/v1/jobs/x/findings"),
    ("POST", "/v1/jobs/x/approve"), ("POST", "/v1/jobs/x/export"), ("GET", "/v1/jobs/x/report"),
    ("POST", "/v1/restore"), ("GET", "/v1/no-such-path"), ("GET", "/"),
])
def test_r1_2_every_path_needs_the_launch_token(client, method, path):
    for headers in ({"Authorization": ""}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Basic {TOKEN}"}):
        response = client.request(method, path, headers=headers)
        problem(response, 401, "unauthorized")
        assert response.headers["www-authenticate"] == "Bearer"


def test_requests_for_another_host_name_are_refused(client):
    problem(client.get("/v1/health", headers={"Host": "clinic.example.org"}), 400, "bad_host")


def test_health_reports_versions_and_unverified_models(client, make_client):
    body = client.get("/v1/health")
    assert body.json() == {"status": "degraded", "engine_version": __version__, "contract_version": CONTRACT_VERSION,
                           "models_verified": False}
    assert body.headers["cache-control"] == "no-store"
    ok = make_client(models_verified=lambda: True).get("/v1/health").json()
    assert ok["status"] == "ok" and ok["models_verified"] is True


# ------------------------------------------------------------------ upload and job state
def test_upload_creates_a_job_in_review_state(client):
    response = upload(client)
    job = response.json()
    assert response.status_code == 201 and set(job) == JOB_KEYS
    assert (job["state"], job["gate"], job["gate_reasons"]) == ("NEEDS_REVIEW", "PASS", {})
    assert (job["source_type"], job["unit_count"], job["unsupported"]) == ("txt", 3, [])
    assert re.fullmatch(r"[0-9a-f]{32}", job["job_id"])
    assert client.get(f"/v1/jobs/{job['job_id']}").json() == job
    problem(client.get("/v1/jobs/unknown"), 404, "job_not_found")


def test_unsupported_and_oversized_uploads_are_refused(client, make_client):
    problem(upload(client, name="scan.tiff"), 415, "unsupported_type")
    problem(upload(client, name="no_extension"), 415, "unsupported_type")
    problem(client.post("/v1/jobs", files={"file": ("bad.txt", b"\xff\xfe\x00", "text/plain")}), 415, "unreadable_file")
    problem(client.post("/v1/jobs", data={"other": "x"}), 422, "invalid_request")
    small = make_client(max_upload_bytes=64)
    problem(upload(small), 413, "file_too_large")


def test_r3_7_unsupported_content_blocks_the_job(make_client):
    client = make_client(adapter=ReferenceTxtAdapter(unsupported=["An embedded file could not be read"]))
    job = upload(client).json()
    assert (job["state"], job["gate"], job["gate_reasons"]) == ("BLOCKED", "BLOCK", {"unsupported_content": 1})
    assert job["unsupported"] == ["An embedded file could not be read"]
    jid = job["job_id"]
    problem(client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}), 409, "wrong_state")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}), 409, "not_approved")


def test_r4_5_engine_failure_blocks_the_job(client, monkeypatch):
    def boom(doc):
        raise RuntimeError("failure quoting Maria Gonzalez")
    monkeypatch.setattr(client.app.state.service.engine, "process_document", boom)
    response = upload(client)
    job = response.json()
    assert response.status_code == 201 and (job["state"], job["gate"]) == ("BLOCKED", "BLOCK")
    assert job["gate_reasons"] == {"detector_error": 1} and "Maria" not in response.text
    view = client.get(f"/v1/jobs/{job['job_id']}/view").json()
    assert {u["redacted"] for u in view["units"]} == {""}


# ------------------------------------------------------------------ view (R2.3-R2.5)
def test_view_pairs_original_and_redacted_highlights(client):
    job = upload(client).json()
    response = client.get(f"/v1/jobs/{job['job_id']}/view")
    units = response.json()["units"]
    assert response.headers["cache-control"] == "no-store" and len(units) == 3
    first = units[0]
    assert set(first) == {"unit_id", "locator", "hidden", "original", "redacted", "highlights_original",
                          "highlights_redacted"}
    assert first["original"] == NOTE.splitlines()[0] and first["hidden"] is False
    assert first["locator"]["kind"] == "text"
    found = {first["original"][h["start"]:h["end"]] for h in first["highlights_original"]}
    assert {"Maria Gonzalez", "4482913"} <= found
    for unit in units:
        assert [h["finding_id"] for h in unit["highlights_redacted"]] == \
               [h["finding_id"] for h in unit["highlights_original"]]
        for h in unit["highlights_redacted"]:
            shown = unit["redacted"][h["start"]:h["end"]]
            assert TOKEN_RE.fullmatch(shown) or shown == "1961", shown
        for value in SEEDED:
            assert value not in unit["redacted"]
    dob = next(h for h in units[1]["highlights_redacted"] if h["category"] == "DATE")
    assert units[1]["redacted"][dob["start"]:dob["end"]] == "1961"


def test_redacted_highlight_is_not_confused_by_the_same_text_earlier_in_the_unit(client):
    line = "Plan for 2026: review on 03/02/2026 with Dr. Jordan Lee."
    job = upload(client, line + "\n").json()
    unit = client.get(f"/v1/jobs/{job['job_id']}/view").json()["units"][0]
    date = next(h for h in unit["highlights_redacted"] if h["category"] == "DATE")
    assert unit["redacted"][date["start"]:date["end"]] == "2026" and date["start"] > unit["redacted"].index("2026")


# ------------------------------------------------------------------ review, approve, export (R2.6, R2.7, R5)
def test_m1_flow_review_approve_export_delete(client):
    job, item = review_job(client)
    jid = job["job_id"]
    assert (job["state"], job["gate"], job["gate_reasons"]) == ("NEEDS_REVIEW", "REVIEW", {"lowercase_name": 1})
    assert item["review_reason"] == "lowercase_name"

    body = problem(client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}), 409, "not_ready")
    assert body["reasons"] == {"lowercase_name": 1}
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}), 409, "not_approved")

    resolved = client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "remove"})
    assert resolved.status_code == 200 and set(resolved.json()) == JOB_KEYS
    assert (resolved.json()["state"], resolved.json()["gate"]) == ("NEEDS_REVIEW", "PASS")

    problem(client.post(f"/v1/jobs/{jid}/approve", json={"attestation": False}), 409, "attestation_required")
    approved = client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    assert approved.status_code == 200 and approved.json()["state"] == "APPROVED"
    problem(client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "keep"}), 409, "wrong_state")

    first = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    assert first.status_code == 200 and first.headers["content-type"].startswith("text/markdown")
    name = NEUTRAL.fullmatch(first.headers["content-disposition"])
    assert name and name.group(2) == "md"
    for value in SEEDED + ["alicia", "gonzalez_maria"]:
        assert value not in first.text and value not in first.headers["content-disposition"]
    assert "methotrexate 15 mg weekly" in first.text
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "EXPORTED"

    second = client.post(f"/v1/jobs/{jid}/export", json={"format": "txt"})
    again = NEUTRAL.fullmatch(second.headers["content-disposition"])
    assert second.headers["content-type"].startswith("text/plain")
    assert int(again.group(1)) == int(name.group(1)) + 1 and second.text == first.text

    assert client.delete(f"/v1/jobs/{jid}").status_code == 204
    problem(client.get(f"/v1/jobs/{jid}"), 404, "job_not_found")
    problem(client.delete(f"/v1/jobs/{jid}"), 404, "job_not_found")


def test_r2_6_only_review_items_can_be_decided(client):
    job, item = review_job(client)
    jid = job["job_id"]
    view = client.get(f"/v1/jobs/{jid}/view").json()
    auto = next(h for u in view["units"] for h in u["highlights_original"] if h["status"] == "auto")
    problem(client.post(f"/v1/jobs/{jid}/findings/{auto['finding_id']}", json={"action": "keep"}), 409, "not_a_review_item")
    problem(client.post(f"/v1/jobs/{jid}/findings/nope", json={"action": "keep"}), 404, "finding_not_found")
    problem(client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "erase"}), 422, "invalid_request")
    kept = client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "keep"}).json()
    assert kept["gate"] == "PASS"
    unit = client.get(f"/v1/jobs/{jid}/view").json()["units"][3]
    shown = next(h for h in unit["highlights_redacted"] if h["finding_id"] == item["finding_id"])
    assert shown["status"] == "kept_by_user" and unit["redacted"][shown["start"]:shown["end"]] == "alicia"


def test_r2_7_reviewer_adds_a_missed_item(client):
    line = "Lives next to the old Brightwater cannery."
    jid = upload(client, line + "\n").json()["job_id"]
    start = line.index("Brightwater")
    body = {"unit_id": "u0000", "start": start, "end": start + 11, "category": "LOCATION"}
    added = client.post(f"/v1/jobs/{jid}/findings", json=body)
    assert added.status_code == 200 and added.json()["gate"] == "PASS"
    unit = client.get(f"/v1/jobs/{jid}/view").json()["units"][0]
    assert "Brightwater" not in unit["redacted"]
    assert [h["status"] for h in unit["highlights_original"]] == ["added_by_user"]
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "unit_id": "u9999"}), 404, "unit_not_found")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "category": "SECRET"}), 422, "unknown_category")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "start": 500, "end": 600}), 422, "invalid_selection")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "start": "4"}), 422, "invalid_request")


def test_r5_2_export_format_rules(client):
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "csv"}), 422, "format_not_allowed")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "docx"}), 422, "invalid_request")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "md", "header": True}), 422, "header_not_available")
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "APPROVED"


def test_r5_4_failed_rescan_blocks_the_download_and_returns_the_job_to_review(make_client):
    client = make_client(writer=ReferenceWriter(leak="Call (419) 555-0182 with results.\n"))
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    response = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    body = problem(response, 409, "export_blocked")
    assert body["reasons"] == {"verifier": 1} and "555-0182" not in response.text
    assert "content-disposition" not in response.headers
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "NEEDS_REVIEW"


def test_report_is_not_available_until_m4(client):
    jid = upload(client).json()["job_id"]
    problem(client.get(f"/v1/jobs/{jid}/report"), 501, "report_not_available")
    problem(client.get("/v1/jobs/unknown/report"), 404, "job_not_found")


# ------------------------------------------------------------------ restore (R7.2, R7.3)
def test_r7_restore_needs_the_pin(client, make_client):
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    exported = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).text
    answer = "Summary: " + exported + " See [DOCTOR-ABC123]."
    problem(client.post("/v1/restore", json={"text": answer}), 403, "pin_required")
    problem(client.post("/v1/restore", json={"text": answer, "pin": "0000"}), 403, "pin_required")
    response = client.post("/v1/restore", json={"text": answer, "pin": PIN})
    body = response.json()
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert "Maria Gonzalez" in body["text"] and "4482913" in body["text"] and "(419) 555-0182" in body["text"]
    assert body["restored"] >= 3 and body["unknown_tokens"] == ["[DOCTOR-ABC123]"]
    no_pin = make_client(pin_check=None)
    problem(no_pin.post("/v1/restore", json={"text": answer, "pin": PIN}), 403, "restore_not_available")


def test_invalid_requests_are_never_echoed_back(client):
    for body in ({"text": ["Maria Gonzalez 4482913"]}, {"txt": "Maria Gonzalez 4482913"}):
        response = client.post("/v1/restore", json=body)
        problem(response, 422, "invalid_request")
        assert "Maria" not in response.text and "4482913" not in response.text
    response = client.post("/v1/restore", content=b"{Maria Gonzalez", headers={"Content-Type": "application/json"})
    problem(response, 422, "invalid_request")
    assert "Maria" not in response.text


# ------------------------------------------------------------------ audit (SEC-3, spec 10)
def test_sec3_every_call_writes_one_phi_free_audit_event(client, vault, capsys):
    job, item = review_job(client)
    jid = job["job_id"]
    client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "remove"})
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    exported = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    client.post("/v1/restore", json={"text": exported.text, "pin": PIN})
    client.post("/v1/restore", json={"text": "Maria Gonzalez 4482913", "pin": "bad"})
    client.get("/v1/health", headers={"Authorization": "Bearer wrong"})
    client.get(f"/v1/jobs/{jid}/report")
    client.delete(f"/v1/jobs/{jid}")
    client.get("/v1/no-such-path")

    out = capsys.readouterr().out
    records = [json.loads(line) for line in out.splitlines()]
    assert [(r["event"], r["outcome"]) for r in records] == [
        ("deidentify", "ok"), ("view", "ok"), ("decision", "ok"), ("approve", "ok"), ("download", "ok"),
        ("restore", "ok"), ("restore", "denied"), ("access_denied", "denied"), ("report", "error"),
        ("job_deleted", "ok"), ("api_error", "refused")]
    assert records[0]["file_type"] == "txt" and records[0]["by_entity"]["MRN"] == 1
    assert records[0]["engine_version"] == __version__ and records[6]["reason"] == "pin_required"
    assert all(r["user_id"] == "local" and r["request_id"] for r in records)
    tokens = TOKEN_RE.findall(exported.text)
    assert tokens
    for raw in SEEDED + ["alicia", FILE_NAME, "gonzalez_maria", jid, item["finding_id"], TOKEN, PIN] + \
            [f"[{category}-{chars}]" for category, chars in tokens]:
        assert raw not in out


# ------------------------------------------------------------------ invariants 4 and 8
def test_invariant4_large_uploads_stay_in_memory(make_client, monkeypatch):
    import tempfile

    from contracts import CanonicalDocument, ContentUnit, Locator

    class SizeOnlyAdapter:
        """Records the upload size without splitting it into units, to keep this test fast."""
        source_type = "txt"
        received = 0

        def read(self, data, job_id):
            SizeOnlyAdapter.received = len(data)
            return CanonicalDocument(job_id, "txt", "0" * 64, [ContentUnit("u0000", "No identifiers here.", Locator("text"))])

    def refuse(self):
        raise AssertionError("upload was moved to a temporary file on disk")
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", refuse)
    payload = "Assessment: stable on current therapy; no new complaints today.\n" * 50_000     # about 3 MB
    response = upload(make_client(adapter=SizeOnlyAdapter()), payload)
    assert response.status_code == 201 and SizeOnlyAdapter.received == len(payload) > 3_000_000


def test_invariant8_messages_are_plain_and_make_no_compliance_claim():
    from app.engine.service import PROBLEMS

    banned = ("hipaa", "de-identified", "deidentified", "compliant", "token", "span", "finding", "detector",
              "gate", "engine", "json", "http", "phi", "exception")
    for code, (status, message) in PROBLEMS.items():
        assert 400 <= status < 600 and message.endswith(".")
        assert not [word for word in banned if re.search(rf"\b{word}\b", message.lower())], code
