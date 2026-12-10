"""API checks of 2026-12-09 (SEC-10): every route was called without the token, with a wrong one, with
the token in the address, with foreign Host headers and with identifiers in paths and bodies; all were
refused without quoting anything. One gap: a JSON body had no size limit (a 60 MB restore text was read
whole). Synthetic data only."""
from tests.app.conftest import PIN


def test_sec10_a_json_body_over_the_limit_is_refused_before_it_is_read(client):
    response = client.post("/v1/restore", content=b'{"text": "' + b"x" * (9 * 1024 * 1024) + b'", "pin": "2468"}',
                           headers={"content-type": "application/json"})
    assert response.status_code == 413 and response.json()["code"] == "text_too_long"


def test_sec10_a_restore_text_over_the_character_limit_is_refused(client):
    response = client.post("/v1/restore", json={"text": "a " * 600_001, "pin": PIN})
    assert response.status_code == 413 and response.json()["code"] == "text_too_long"


def test_sec10_a_restore_text_within_the_limit_still_works(client):
    response = client.post("/v1/restore", json={"text": "Nothing to restore here.", "pin": PIN})
    assert response.status_code == 200


def giant_page_pdf() -> bytes:
    from tests.fixtures.synthetic import generate as g
    pdf = g.PdfBuilder()
    pdf.page(g.text_stream(["Assessment: seropositive RA; methotrexate 15 mg weekly."]))
    return pdf.build().replace(b"/MediaBox [0 0 612 792]", b"/MediaBox [0 0 14400 14400]")


def test_sec10_a_page_too_large_to_draw_offers_text_downloads_and_says_why_it_is_not_shown(make_client):
    from app.engine.main import default_registry
    client = make_client(registry=default_registry())
    job = client.post("/v1/jobs", files={"file": ("a.pdf", giant_page_pdf(), "application/pdf")}).json()
    assert "pdf" not in job["export_formats"] and "txt" in job["export_formats"]
    page = client.get(f"/v1/jobs/{job['job_id']}/pages/1?version=shared")
    assert page.status_code == 413 and page.json()["code"] == "page_too_large"
    assert client.post(f"/v1/jobs/{job['job_id']}/approve", json={"attestation": True}).status_code == 200
    assert client.post(f"/v1/jobs/{job['job_id']}/export", json={"format": "txt"}).status_code == 200
