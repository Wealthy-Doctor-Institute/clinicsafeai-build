"""What this is for: one person puts out a file, another finds it and can have the real names back (D-62)."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from .conftest import NOTE, PASSWORD, SEEDED


def test_d62_one_person_puts_out_a_file_and_another_finds_and_restores_it(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    _, coded = sarah.shares()
    assert not any(value.encode() in coded for value in SEEDED)

    found = omar.search("gonzalez").json()
    assert found["names"] is True and len(found["items"]) == 1
    file = found["items"][0]
    assert file["patients"] == ["Maria Gonzalez"] and file["made_by"] == "Sarah Lee" and file["mine"] is False
    assert omar.call("GET", f"/shared/{file['file_id']}").content == coded                 # as it was saved
    restored = omar.call("POST", f"/shared/{file['file_id']}/names")
    assert restored.status_code == 200 and b"Maria Gonzalez" in restored.content and b"4482913" in restored.content
    assert restored.headers["content-disposition"].startswith('attachment; filename="restored_')
    assert int(restored.headers["x-restored-count"]) >= 3 and restored.headers["x-unknown-count"] == "0"


def test_d62_an_answer_of_the_ai_is_restored_by_someone_else(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar", roles=("restore",))
    _, coded = sarah.shares()
    answer = omar.call("POST", "/restore", json={"text": "Letter about " + coded.decode().split("Patient: ")[1][:16]})
    assert answer.json()["text"] == "Letter about Maria Gonzalez" and answer.json()["unknown_tokens"] == []


def test_d62_a_patient_has_one_code_for_the_whole_clinic(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    code = lambda data: data.decode().split("Patient: ")[1][:16]                        # noqa: E731
    first = sarah.shares()[1]
    second = omar.shares(NOTE.replace("Maria Gonzalez", "Gonzalez, Maria").replace("15 mg", "20 mg"))[1]
    assert code(first) == code(second) and first != second


@pytest.mark.parametrize("query, hits", [("maria", 1), ("Gonzalez, Maria", 1), ("smith", 0), ("deidentified_", 2), ("", 2)])
def test_d62_a_file_is_found_by_its_patient_or_its_name(clinic, query, hits):
    sarah = clinic.set_up()
    sarah.shares()
    sarah.shares(NOTE.replace("Maria Gonzalez", "Theo Lindqvist").replace("4482913", "7719264"))
    assert len(sarah.search(query).json()["items"]) == hits


def test_d62_a_file_is_found_by_a_code_in_it(clinic):
    sarah = clinic.set_up()
    code = sarah.shares()[1].decode().split("Patient: ")[1][:16]
    assert len(sarah.search(code).json()["items"]) == 1
    assert len(sarah.search(code.strip("[]").lower()).json()["items"]) == 1


def test_d62_someone_who_may_not_restore_sees_no_name_and_cannot_search_by_one(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar", roles=("check",))
    _, coded = sarah.shares()
    listed = omar.search()
    assert listed.json()["names"] is False and not any(value in listed.text for value in SEEDED)
    assert omar.search("gonzalez").json()["items"] == []                      # not even whether there is one
    file_id = listed.json()["items"][0]["file_id"]
    assert omar.call("GET", f"/shared/{file_id}").content == coded
    assert omar.call("POST", f"/shared/{file_id}/names").json()["code"] == "not_allowed"
    assert omar.call("POST", "/restore", json={"text": coded.decode()}).json()["code"] == "not_allowed"


def test_d62_what_one_person_has_open_does_not_exist_for_another(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    job = sarah.upload()["job_id"]
    for method, path, body in (("GET", f"/jobs/{job}", None), ("GET", f"/jobs/{job}/view", None), ("DELETE", f"/jobs/{job}", None),
                               ("POST", f"/jobs/{job}/approve", {"attestation": True}), ("GET", f"/jobs/{job}/report", None),
                               ("POST", f"/jobs/{job}/export", {"format": "txt"})):
        assert omar.call(method, path, json=body).json()["code"] == "job_not_found", path
    assert omar.call("GET", "/history").json()["items"] == [] and len(sarah.call("GET", "/history").json()["items"]) == 1
    assert sarah.call("GET", f"/jobs/{job}").status_code == 200


def test_sec6_signing_out_closes_ones_own_files_only(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    clinic.server.vault.set_word_lists({"always": [{"text": "Bluebird", "category": "ORGANIZATION"}], "never": []})
    kept, gone = sarah.upload()["job_id"], omar.upload("Seen at Bluebird today.\n")["job_id"]
    omar.call("DELETE", "/session")
    assert gone not in clinic.server.engine._jobs and sarah.call("GET", f"/jobs/{kept}/view").status_code == 200
    assert "Bluebird" not in sarah.shares("Seen at Bluebird today.\n")[1].decode()           # the clinic's lists still hold


def test_d62_downloads_of_two_people_never_have_one_name(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    for who in (sarah, omar, sarah):
        who.shares()
    names = [f["name"] for f in sarah.search().json()["items"]]
    assert len(set(names)) == 3 and all(n.startswith("deidentified_") for n in names)


def test_d62_the_same_download_again_takes_the_place_of_the_first(clinic):
    sarah = clinic.set_up()
    job, _ = sarah.shares()
    sarah.call("POST", f"/jobs/{job}/export", json={"format": "txt"})
    sarah.call("POST", f"/jobs/{job}/export", json={"format": "md"})
    assert sorted(f["kind"] for f in sarah.search().json()["items"]) == ["md", "txt"]


def test_d62_a_file_that_is_changed_again_is_shared_no_longer(clinic):
    sarah = clinic.set_up()
    job, _ = sarah.shares()
    assert sarah.call("DELETE", f"/jobs/{job}/approve").status_code == 200
    assert sarah.search().json()["items"] == []


def test_d62_who_shared_a_file_or_a_manager_takes_it_away(clinic):
    sarah = clinic.set_up()
    omar, ann = clinic.add(sarah, "omar"), clinic.add(sarah, "ann", name="Ann Wu")
    omar.shares()
    omar.shares(NOTE.replace("4482913", "4482914"))
    first, second = [f["file_id"] for f in ann.search().json()["items"]]
    assert ann.call("DELETE", f"/shared/{first}").json()["code"] == "not_allowed"
    assert omar.call("DELETE", f"/shared/{first}").status_code == 204
    assert sarah.call("DELETE", f"/shared/{second}").status_code == 204
    assert sarah.call("DELETE", f"/shared/{second}").json()["code"] == "shared_not_found"


def test_r7_4_deleting_a_patient_deletes_the_shared_files_too(clinic):
    sarah = clinic.set_up()
    code = sarah.shares()[1].decode().split("Patient: ")[1][:16]
    sarah.shares("Patient: Theo Lindqvist  MRN: 7719264\n")
    from .conftest import PASSWORD
    gone = sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD})
    assert gone.status_code == 200 and gone.json()["documents"] >= 1
    assert [f["patients"] for f in sarah.search().json()["items"]] == [["Theo Lindqvist"]]
    assert sarah.call("POST", "/clinic/patients/delete", json={"token": "x", "password": PASSWORD}).json()["code"] == "invalid_token"


def test_d62_a_word_document_comes_back_as_one_with_the_names_in_it(clinic):
    from tests.fixtures.synthetic import generate

    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar")
    data = generate.docx_note().data
    job = sarah.call("POST", "/jobs", files={"file": ("a.docx", data, "application/octet-stream")}).json()
    while True:                                                                          # hide everything asked about
        view = sarah.call("GET", f"/jobs/{job['job_id']}/view").json()
        ask = [i for u in view["units"] for i in u["highlights_original"] if i["status"] == "review"]
        if not ask:
            break
        sarah.call("POST", f"/jobs/{job['job_id']}/findings/{ask[0]['finding_id']}", json={"action": "remove"})
    assert sarah.call("POST", f"/jobs/{job['job_id']}/approve", json={"attestation": True}).status_code == 200, json.dumps(job)
    assert sarah.call("POST", f"/jobs/{job['job_id']}/export", json={"format": "docx"}).status_code == 200
    file = omar.search().json()["items"][0]
    back = omar.call("POST", f"/shared/{file['file_id']}/names")
    assert file["kind"] == "docx" and back.content[:2] == b"PK" and int(back.headers["x-restored-count"]) > 0


# -- the original, as it was before the names were taken out ------------------------------------------------
def test_d62_someone_else_can_have_the_original_exactly_as_it_was(clinic):
    sarah = clinic.set_up()
    omar = clinic.add(sarah, "omar", roles=("restore",))
    sarah.shares()
    file = omar.search("gonzalez").json()["items"][0]
    original = omar.call("POST", f"/shared/{file['file_id']}/original")
    assert file["original"] is True and original.status_code == 200 and original.content == NOTE.encode()       # byte for byte
    name = original.headers["content-disposition"].split('"')[1]
    assert name == file["name"].replace("deidentified_", "original_") and original.headers["content-type"].startswith("text/plain")


def test_sec8_the_original_is_for_people_who_may_see_names(clinic):
    sarah = clinic.set_up()
    ann = clinic.add(sarah, "ann", roles=("check", "manage"))
    sarah.shares()
    file = ann.search().json()["items"][0]
    refused = ann.call("POST", f"/shared/{file['file_id']}/original")
    assert (refused.status_code, refused.json()["code"]) == (403, "not_allowed") and file["original"] is False
    assert ann.call("GET", f"/shared/{file['file_id']}/original").status_code == 405                    # never an address


def test_sec4_an_original_is_only_in_the_encrypted_vault(clinic):
    sarah = clinic.set_up()
    sarah.shares()
    clinic.server.back_up(again=True)
    for path in clinic.server.files.home.rglob("*"):
        assert not path.is_file() or not any(value.encode() in path.read_bytes() for value in SEEDED), path.name


def test_r74_the_original_goes_with_the_file(clinic):
    sarah = clinic.set_up()
    vault = clinic.server.vault
    held = lambda: vault.counts()["documents"]                                                            # noqa: E731
    job, _ = sarah.shares()
    sarah.call("POST", f"/jobs/{job}/export", json={"format": "md"})                                     # a second type: one original
    files = sarah.search().json()["items"]
    assert len(files) == 2 and held() == 1
    sarah.call("DELETE", f"/shared/{files[0]['file_id']}")
    assert held() == 1 and sarah.call("POST", f"/shared/{files[1]['file_id']}/original").status_code == 200
    sarah.call("DELETE", f"/shared/{files[1]['file_id']}")
    assert held() == 0 and sarah.call("POST", f"/shared/{files[1]['file_id']}/original").json()["code"] == "shared_not_found"

    sarah.call("POST", f"/jobs/{job}/export", json={"format": "txt"})
    assert held() == 1
    sarah.call("DELETE", f"/jobs/{job}/approve")                                                          # changed again: not shared
    assert held() == 0
    _, coded = sarah.shares()
    code = coded.decode().split("Patient: ")[1][:16]
    counts = sarah.call("POST", "/clinic/patients/delete", json={"token": code, "password": PASSWORD}).json()
    assert held() == 0 and counts["documents"] == 1                                                       # one file, not two


def test_r74_an_original_is_kept_as_long_as_its_file(clinic):
    sarah = clinic.set_up()
    sarah.shares()
    vault = clinic.server.vault
    vault.purge(now=datetime.now(timezone.utc) + timedelta(days=364))
    assert vault.counts()["documents"] == 1
    vault.purge(now=datetime.now(timezone.utc) + timedelta(days=366))
    assert vault.counts()["documents"] == 0 and sarah.search().json()["items"] == []


def test_sec3_having_an_original_is_in_the_log_without_a_name(clinic, caplog):
    sarah = clinic.set_up()
    sarah.shares()
    file_id = sarah.search().json()["items"][0]["file_id"]
    caplog.clear()
    sarah.call("POST", f"/shared/{file_id}/original")
    [event] = [json.loads(r.message[r.message.index("{"):]) for r in caplog.records if "shared_original" in r.message]
    assert (event["user_id"], event["shared_id"], event["outcome"]) == (sarah.account_id, file_id, "ok")
    assert not any(value in json.dumps(event) for value in SEEDED)
