"""One decision per distinct value, and decisions remembered for later files, through the engine
service (R2.6, SEC-3, D-53, contract 0.12.0). Synthetic data only; rules detector."""

import json

from tests.app.conftest import upload

NOTE = "\n".join(["Patient: Maria Gonzalez  MRN: 4482913",
                  *[f"Visit {n}: spoke with her daughter alicia about meds." for n in range(10)],
                  "Met with nurse grace about the plan."]) + "\n"
LATER = "Patient: John Smith  MRN: 5512345\nHer daughter alicia drove her in.\nSaw nurse grace again.\n"


def items(client, jid: str) -> list[dict]:
    view = client.get(f"/v1/jobs/{jid}/view").json()
    out = []
    for unit in view["units"]:
        for h in unit["highlights_original"]:
            out.append({**h, "text": unit["original"][h["start"]:h["end"]]})
    return out


def to_check(client, jid: str) -> list[str]:
    return [i["text"] for i in items(client, jid) if i["status"] == "review"]


def decide(client, jid: str, text: str, **body):
    target = next(i for i in items(client, jid) if i["text"] == text and i["status"] == "review")
    return client.post(f"/v1/jobs/{jid}/findings/{target['finding_id']}", json=body)


def test_r2_6_d53_the_view_carries_groups_and_ordinary_words(client):
    jid = upload(client, NOTE).json()["job_id"]
    alicia = [i for i in items(client, jid) if i["text"] == "alicia"]
    assert len(alicia) == 10 and len({i["group"] for i in alicia}) == 1 and {i["group_size"] for i in alicia} == {10}
    assert {i["ordinary_word"] for i in alicia} == {False}
    grace = next(i for i in items(client, jid) if i["text"] == "grace")
    assert grace["ordinary_word"] is True and grace["group_size"] == 1


def test_r2_6_d53_scope_same_decides_the_group_and_the_default_decides_one(client):
    jid = upload(client, NOTE).json()["job_id"]
    assert decide(client, jid, "alicia", action="remove").status_code == 200
    assert to_check(client, jid).count("alicia") == 9                     # no scope: one item, as before
    answer = decide(client, jid, "alicia", action="remove", scope="same")
    assert answer.status_code == 200, answer.text
    assert to_check(client, jid) == ["grace"]


def test_d53_an_unknown_scope_is_refused(client):
    jid = upload(client, NOTE).json()["job_id"]
    answer = decide(client, jid, "alicia", action="remove", scope="every")
    assert answer.status_code == 422 and answer.json()["code"] == "invalid_request"
    assert to_check(client, jid).count("alicia") == 10


def test_sec3_d53_a_group_decision_writes_one_audit_event_with_counts_only(client, capsys):
    jid = upload(client, NOTE).json()["job_id"]
    capsys.readouterr()
    decide(client, jid, "alicia", action="remove", scope="same", remember=True)
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    decisions = [r for r in records if r["event"] == "decision"]
    assert len(decisions) == 1 and decisions[0]["review_items"] == 10
    text = json.dumps(records)
    for raw in ("alicia", "Gonzalez", "4482913", jid):
        assert raw not in text


def test_r2_6_d53_hidden_and_remembered_it_is_not_asked_in_the_next_file(client):
    jid = upload(client, NOTE).json()["job_id"]
    assert decide(client, jid, "alicia", action="remove", scope="same", remember=True).status_code == 200
    remembered = client.get("/v1/wordlists").json()["remembered"]
    assert [(e["text"], e["category"], e["action"]) for e in remembered] == [("alicia", "PERSON", "replace")]
    later = upload(client, LATER).json()["job_id"]
    assert to_check(client, later) == ["grace"]
    shared = " ".join(u["redacted"] for u in client.get(f"/v1/jobs/{later}/view").json()["units"])
    assert "alicia" not in shared
    lists = client.get("/v1/wordlists").json()
    assert client.put("/v1/wordlists", json={**lists, "remembered": []}).status_code == 200
    again = upload(client, LATER).json()["job_id"]
    assert to_check(client, again) == ["alicia", "grace"]


def test_d53_shown_and_remembered_for_an_ordinary_word_only(client):
    jid = upload(client, NOTE).json()["job_id"]
    refused = decide(client, jid, "alicia", action="keep", scope="same", remember=True)
    assert refused.status_code == 409 and refused.json()["code"] == "cannot_remember"
    assert to_check(client, jid).count("alicia") == 10                    # nothing was decided
    assert client.get("/v1/wordlists").json()["remembered"] == []
    assert decide(client, jid, "grace", action="keep", remember=True).status_code == 200
    later = upload(client, LATER).json()["job_id"]
    assert to_check(client, later) == ["alicia"]


def test_d53_a_put_without_remembered_keeps_them_and_remember_is_ignored_for_reopen(client):
    jid = upload(client, NOTE).json()["job_id"]
    decide(client, jid, "alicia", action="remove", scope="same", remember=True)
    assert client.put("/v1/wordlists", json={"always": [], "never": ["seropositive"]}).status_code == 200
    assert [e["text"] for e in client.get("/v1/wordlists").json()["remembered"]] == ["alicia"]
    target = next(i for i in items(client, jid) if i["text"] == "alicia")
    back = client.post(f"/v1/jobs/{jid}/findings/{target['finding_id']}",
                       json={"action": "reopen", "scope": "same", "remember": True})
    assert back.status_code == 200 and to_check(client, jid).count("alicia") == 10
    assert client.get("/v1/wordlists").json()["remembered"] == []        # taken back with the decision (D-56)
