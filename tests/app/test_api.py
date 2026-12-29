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
JOB_KEYS = {"job_id", "state", "gate", "gate_reasons", "source_type", "unit_count", "unsupported", "warnings",
            "export_formats", "task_id"}            # export_formats: D-33; task_id: D-35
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
                for method in item if method in ("get", "post", "put", "delete")
                and item[method].get("x-mode") != "clinic"}       # the server's own: tests/clinic/test_doors.py
    routed = {(r.path, m) for r in client.app.routes if isinstance(r, Route) for m in r.methods if m != "HEAD"}
    assert routed == contract - NOT_YET_SERVED


# In contract 0.2.0 but not served yet. Remove each entry in the pull request that adds the route.
NOT_YET_SERVED: set = set()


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
                           "models_verified": False, "models_loading": False, "text_recognition": False,
                           "drive_encrypted": False}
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
    assert job["export_formats"] == ["txt", "md"]            # its own type first (D-33)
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


def test_r5_4_d25_a_kept_item_stays_kept_and_downloads(client, monkeypatch):
    """D-25 (replaces D-22): the reviewer keeps an item the second check still reports. It leaves
    the list, the file can be approved, and the download re-scan permits the kept text."""
    import re

    from deid.pipeline import Deidentifier

    def residual(self, output, protected):    # a second check that reports "alicia" wherever it shows
        return [{"start": m.start(), "end": m.end(), "entity": "PERSON", "score": 0.6, "engine": "openmed",
                 "text": m.group(), "verifier": "openmed"}
                for m in re.finditer(r"alicia", output) if not any(a <= m.start() < b for a, b in protected)]

    monkeypatch.setattr(Deidentifier, "residual", residual)
    job, item = review_job(client)
    jid = job["job_id"]
    kept = client.post(f"/v1/jobs/{jid}/findings/{item['finding_id']}", json={"action": "keep"}).json()
    assert (kept["state"], kept["gate"], kept["gate_reasons"]) == ("NEEDS_REVIEW", "PASS", {})
    view = client.get(f"/v1/jobs/{jid}/view").json()
    again = next(h for u in view["units"] for h in u["highlights_original"] if h["finding_id"] == item["finding_id"])
    assert again["status"] == "kept_by_user"
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    saved = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    assert saved.status_code == 200 and "alicia" in saved.text


def test_r2_6_d41_replaced_words_and_review_items_can_be_decided(client):
    job, item = review_job(client)
    jid = job["job_id"]
    view = client.get(f"/v1/jobs/{jid}/view").json()
    auto = next(h for u in view["units"] for h in u["highlights_original"] if h["status"] == "auto")
    shown = client.post(f"/v1/jobs/{jid}/findings/{auto['finding_id']}", json={"action": "keep"})
    assert shown.status_code == 200                                      # D-41: an automatic replacement
    units = client.get(f"/v1/jobs/{jid}/view").json()["units"]
    back = next(h for u in units for h in u["highlights_redacted"] if h["finding_id"] == auto["finding_id"])
    assert back["status"] == "kept_by_user"
    assert client.post(f"/v1/jobs/{jid}/findings/{auto['finding_id']}", json={"action": "remove"}).status_code == 200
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
    mine = unit["highlights_original"][0]["finding_id"]
    problem(client.post(f"/v1/jobs/{jid}/findings/{mine}", json={"action": "keep"}), 409, "not_a_review_item")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "unit_id": "u9999"}), 404, "unit_not_found")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "category": "SECRET"}), 422, "unknown_category")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "start": 500, "end": 600}), 422, "invalid_selection")
    problem(client.post(f"/v1/jobs/{jid}/findings", json={**body, "start": "4"}), 422, "invalid_request")


def test_r5_2_export_format_rules(client):
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "csv"}), 422, "format_not_allowed")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "docx"}), 422, "format_not_allowed")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "xlsx"}), 422, "format_not_allowed")
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "rtf"}), 422, "invalid_request")
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "APPROVED"


def test_r5_5_optional_header_line_names_no_one_and_is_not_rescanned(make_client):
    import re as _re
    from datetime import date
    client = make_client()
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    response = client.post(f"/v1/jobs/{jid}/export", json={"format": "md", "header": True})
    first = response.text.splitlines()[0]
    assert response.status_code == 200          # the date in the header line is not a finding
    assert _re.fullmatch(r"Safe Harbor candidate, \d{4}-\d{2}-\d{2}, engine [0-9A-Za-z.+-]+", first)
    assert date.today().isoformat() in first
    for value in ("Maria", "Gonzalez", "4482913", "patient_maria"):
        assert value not in response.text


def test_r5_5_header_is_not_available_for_csv(make_client):
    from documents import CsvAdapter
    from tests.fixtures.synthetic import generate
    client = make_client(adapter=CsvAdapter())
    fixture = generate.csv_table()
    jid = client.post("/v1/jobs", files={"file": ("table.csv", fixture.data, "text/csv")}).json()["job_id"]
    view = client.get(f"/v1/jobs/{jid}").json()
    if view["state"] == "NEEDS_REVIEW" and view["gate"] == "PASS":
        client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
        problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "csv", "header": True}), 422,
                "header_not_available")


def test_r5_4_failed_rescan_blocks_the_download_and_returns_the_job_to_review(make_client):
    client = make_client(writer=ReferenceWriter(leak="Call (419) 555-0182 with results.\n"))
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    response = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    body = problem(response, 409, "export_blocked")
    assert body["reasons"] == {"verifier": 1} and "555-0182" not in response.text
    assert "content-disposition" not in response.headers
    job = client.get(f"/v1/jobs/{jid}").json()
    assert job["state"] == "NEEDS_REVIEW" and job["gate"] == "REVIEW"
    assert job["gate_reasons"] == {"export_rescan": 1}
    # QA-013: the reviewer reads the file again and confirms again; nothing else is asked of them.
    # The confirmation is required, and every later download is checked again as it is written.
    problem(client.post(f"/v1/jobs/{jid}/approve", json={"attestation": False}), 409, "attestation_required")
    assert client.get(f"/v1/jobs/{jid}").json()["gate_reasons"] == {"export_rescan": 1}
    again = client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    assert again.status_code == 200 and again.json()["state"] == "APPROVED" and again.json()["gate_reasons"] == {}
    response = client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    problem(response, 409, "export_blocked")
    assert "555-0182" not in response.text and "content-disposition" not in response.headers


def join_only_check(client, monkeypatch, value, category="ORGANIZATION"):
    """The model sees `value` as identifying only in the joined text of a download."""
    engine = client.app.state.service.engine
    real = engine._deid.residual

    def check(text, protected):
        hits = real(text, protected)
        if "\n" in text and value in text:
            start = text.index(value)
            if not any(a <= start < b for a, b in protected):
                hits.append({"entity": category, "start": start, "end": start + len(value),
                             "engine": "openmed", "score": 0.7})
        return hits

    monkeypatch.setattr(engine._deid, "residual", check)


@pytest.mark.parametrize("decision", ["keep", "remove"])
def test_r5_4_words_that_read_differently_in_the_download_are_asked_before_approval(client, monkeypatch, decision):
    """D-51: the download is written and checked when the reviewer approves. A word that reads as
    identifying only there becomes an item with its reason, the approval waits, nothing is saved."""
    join_only_check(client, monkeypatch, "ExampleTool")
    jid = upload(client, NOTE + "Tools include ExampleTool.\n").json()["job_id"]
    url = f"/v1/jobs/{jid}"
    asked = client.post(url + "/approve", json={"attestation": True})
    body = problem(asked, 409, "download_check")
    assert body["reasons"] == {"download_check": 1} and "1 word" in body["message"]
    assert "ExampleTool" not in asked.text
    job = client.get(url).json()
    assert job["state"] == "NEEDS_REVIEW" and job["gate"] == "REVIEW"
    unit = client.get(url + "/view").json()["units"][-1]
    item, = unit["highlights_original"]
    assert item["status"] == "review" and item["review_reason"] == "download_check"
    assert unit["original"][item["start"]:item["end"]] == "ExampleTool" and "ExampleTool" not in unit["redacted"]
    assert client.post(url + "/findings/" + item["finding_id"], json={"action": decision}).json()["gate"] == "PASS"
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    saved = client.post(url + "/export", json={"format": "txt"})
    assert saved.status_code == 200 and ("ExampleTool" in saved.text) == (decision == "keep")
    assert not any(value in saved.text for value in SEEDED)


def test_r5_4_a_download_in_another_type_asks_about_new_words_too(client, monkeypatch):
    """The check before approval writes the file's own type; another type is checked as it is
    written and its new words come back as items, not as a stop with nothing to decide."""
    jid = upload(client, NOTE + "Tools include ExampleTool.\n").json()["job_id"]
    url = f"/v1/jobs/{jid}"
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    join_only_check(client, monkeypatch, "ExampleTool")
    stopped = client.post(url + "/export", json={"format": "md"})
    body = problem(stopped, 409, "export_blocked")
    assert "highlighted" in body["message"] and "ExampleTool" not in stopped.text
    unit = client.get(url + "/view").json()["units"][-1]
    item, = unit["highlights_original"]
    assert item["review_reason"] == "download_check"
    client.post(url + "/findings/" + item["finding_id"], json={"action": "remove"})
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    assert client.post(url + "/export", json={"format": "md"}).status_code == 200


def test_r5_4_approved_words_no_item_can_hold_do_not_loop(client, monkeypatch):
    """A hit that runs over a decided item cannot be an item of its own; the words were approved,
    so the approval and the download go ahead instead of stopping with nothing to decide."""
    join_only_check(client, monkeypatch, "include ExampleTool")
    jid = upload(client, NOTE + "Tools include ExampleTool.\n").json()["job_id"]
    url = f"/v1/jobs/{jid}"
    # The reviewer has already shown "ExampleTool" as written; "include" alone is no identifier.
    view = client.get(url + "/view").json()["units"][-1]
    start = view["original"].index("ExampleTool")
    client.post(url + "/findings", json={"unit_id": view["unit_id"], "start": start,
                                         "end": start + 11, "category": "ORGANIZATION"})
    item, = client.get(url + "/view").json()["units"][-1]["highlights_original"]
    client.post(url + "/findings/" + item["finding_id"], json={"action": "keep"})
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    assert client.post(url + "/export", json={"format": "txt"}).status_code == 200


def test_r5_4_text_the_format_added_says_what_to_do(make_client):
    client = make_client(writer=ReferenceWriter(leak="Call (419) 555-0182 with results.\n"))
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    body = problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}), 409, "export_blocked")
    assert "not in the version you approved" in body["message"] and ".txt" in body["message"]


def test_r5_4_error_during_verification_is_distinct_from_a_finding(client, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("sensitive internal failure")

    monkeypatch.setattr(client.app.state.service.engine, "rescan_export", unavailable)
    url = "/v1/jobs/" + upload(client).json()["job_id"]
    assert client.post(url + "/approve", json={"attestation": True}).status_code == 200
    response = client.post(url + "/export", json={"format": "txt"})
    body = problem(response, 409, "export_blocked")
    assert "could not finish" in body["message"] and "sensitive" not in response.text
    assert "content-disposition" not in response.headers
    assert client.get(url).json()["state"] == "NEEDS_REVIEW"


def test_r5_4_a_failed_rescan_after_a_download_also_returns_the_job_to_review(make_client):
    # Approval writes the download once to check it (D-51), the first export a second time.
    client = make_client(writer=ReferenceWriter(leak="Call (419) 555-0182 with results.\n", leak_after=2))
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    assert client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}).status_code == 200
    assert client.get(f"/v1/jobs/{jid}").json()["state"] == "EXPORTED"
    problem(client.post(f"/v1/jobs/{jid}/export", json={"format": "md"}), 409, "export_blocked")
    job = client.get(f"/v1/jobs/{jid}").json()
    assert job["state"] == "NEEDS_REVIEW" and job["gate_reasons"] == {"export_rescan": 1}


def test_r5_4_the_rescan_reason_clears_when_the_reviewer_acts(make_client):
    client = make_client(writer=ReferenceWriter(leak="Call (419) 555-0182 with results.\n"))
    jid = upload(client).json()["job_id"]
    client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True})
    client.post(f"/v1/jobs/{jid}/export", json={"format": "md"})
    units = client.get(f"/v1/jobs/{jid}/view").json()["units"]
    unit = next(u for u in units if "seropositive" in u["original"])
    start = unit["original"].find("seropositive")
    added = client.post(f"/v1/jobs/{jid}/findings", json={"unit_id": unit["unit_id"], "start": start,
                                                         "end": start + 12, "category": "ID"})
    assert added.status_code == 200
    job = client.get(f"/v1/jobs/{jid}").json()
    assert "export_rescan" not in job["gate_reasons"]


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
        ("restore", "ok"), ("restore", "denied"), ("access_denied", "denied"), ("report", "ok"),
        ("job_deleted", "ok"), ("api_error", "refused")]
    assert records[0]["file_type"] == "txt" and records[0]["by_entity"]["MRN"] == 1
    assert records[0]["engine_version"] == __version__ and records[6]["reason"] == "pin_required"
    assert all(r["user_id"] == "local" and r["request_id"] for r in records)
    tokens = TOKEN_RE.findall(exported.text)
    assert tokens
    # Request ids are random hex and timestamps are digits: either can contain a short value such
    # as the PIN by chance, so the search covers every other field.
    fields = json.dumps([{k: v for k, v in r.items() if k not in ("request_id", "ts")} for r in records])
    for raw in SEEDED + ["alicia", FILE_NAME, "gonzalez_maria", jid, item["finding_id"], TOKEN, PIN] + \
            [f"[{category}-{chars}]" for category, chars in tokens]:
        assert raw not in fields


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
    from app.engine.problems import PROBLEMS

    banned = ("hipaa", "de-identified", "deidentified", "compliant", "token", "span", "finding", "detector",
              "gate", "engine", "json", "http", "phi", "exception")
    for code, (status, message) in PROBLEMS.items():
        assert 400 <= status < 600 and message.endswith(".")
        assert not [word for word in banned if re.search(rf"\b{word}\b", message.lower())], code


def test_half_a_sign_in_a_request_is_read_and_never_stops_the_app(client):
    """An answer cut in the middle of an emoji, as copied from a chat, holds half a Unicode character (R7.1): the
    rest is read, and the half is shown as the usual mark for a sign that cannot be read."""
    answer = client.post("/v1/restore", content=b'{"pin": "%s", "text": "Dose stays the same \\ud83d. Whole: \\ud83d\\ude00"}' % PIN.encode(), headers={"content-type": "application/json"})
    assert answer.status_code == 200, answer.text
    assert answer.json()["text"] == "Dose stays the same \ufffd. Whole: \U0001f600"
    added = client.put("/v1/preferences", content=b'{"language": "\\ud83d"}', headers={"content-type": "application/json"})
    assert added.status_code == 422
