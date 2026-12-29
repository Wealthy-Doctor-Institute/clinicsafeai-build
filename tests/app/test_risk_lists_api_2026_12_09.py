"""Table risk and the clinic's word lists through the engine service (contract 0.9.0, D-47).
Synthetic data only; rules detector."""

from app.engine.main import default_registry
from tests.app.conftest import upload

CSV = ("MRN,Age,Sex,ZIP,Diagnosis\n"
       "4482913,47,F,43604,Rheumatoid arthritis\n5519027,43,F,43604,Rheumatoid arthritis\n"
       "6603318,41,F,43604,Rheumatoid arthritis\n7730215,45,F,43604,Rheumatoid arthritis\n"
       "8812046,48,F,43604,Rheumatoid arthritis\n9921357,72,M,43612,Gout\n")


def send_csv(client):
    answer = client.post("/v1/jobs", files={"file": ("patients.csv", CSV.encode(), "text/csv")})
    assert answer.status_code == 201, answer.text
    return answer.json()["job_id"]


def test_d47_the_risk_of_a_table_and_a_coarsened_column(make_client):
    client = make_client(registry=default_registry())
    jid = send_csv(client)
    found = client.get(f"/v1/jobs/{jid}/risk").json()
    assert found["applies"] and found["at_risk"] == 6 and found["rows"] == 6
    best = found["suggestions"][0]
    assert best["action"] == "age_band" and best["at_risk_after"] == 1
    done = client.post(f"/v1/jobs/{jid}/risk", json={"sheet": best["sheet"], "column": best["column"], "action": "age_band"})
    assert done.status_code == 200, done.text
    assert client.get(f"/v1/jobs/{jid}/risk").json()["at_risk"] == 1
    ages = [u["redacted"] for u in client.get(f"/v1/jobs/{jid}/view").json()["units"]
            if u["locator"]["col"] == best["column"] and u["locator"]["row"] > 0]
    assert ages == ["40-49"] * 5 + ["70-79"]
    wrong = client.post(f"/v1/jobs/{jid}/risk", json={"sheet": 0, "column": 0, "action": "age_band"})
    assert wrong.status_code == 422 and wrong.json()["code"] == "column_not_found"
    text = upload(client).json()["job_id"]
    assert client.get(f"/v1/jobs/{text}/risk").json()["applies"] is False


def _lists(answer) -> dict:
    """The lists alone: which lists they are (`version`, contract 0.16.0) is tested in tests/clinic."""
    said = answer.json()
    assert said.pop("version") and said.pop("hidden") == 0
    return said


def test_d47_word_lists_are_kept_and_used_for_the_next_file(client):
    assert _lists(client.get("/v1/wordlists")) == {"always": [], "never": [], "remembered": []}   # 0.12.0: remembered
    lists = {"always": [{"text": "Larkspur Wing", "category": "LOCATION"}], "never": ["seropositive"]}
    saved = client.put("/v1/wordlists", json=lists)
    assert saved.status_code == 200 and _lists(saved) == {**lists, "remembered": []}
    jid = upload(client, "Seen in the Larkspur Wing for seropositive RA.\n").json()["job_id"]
    shared = client.get(f"/v1/jobs/{jid}/view").json()["units"][0]["redacted"]
    assert "Larkspur" not in shared and "[LOCATION-" in shared and "seropositive" in shared
    bad = client.put("/v1/wordlists", json={"always": [], "never": ["4482913"]})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_word_lists"
    untyped = client.put("/v1/wordlists", json={"always": [{"text": "Larkspur Wing", "category": "NOPE"}], "never": []})
    assert untyped.status_code == 422
    assert _lists(client.get("/v1/wordlists")) == {**lists, "remembered": []}   # a refused change leaves the lists as they were
