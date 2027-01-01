"""A name that stands once in a file has one code there, and Restore names writes it once (bug hunt of 2027-01-01).
Through the service. Invented people only."""

import json

import pytest

from app.engine.main import default_registry

from .test_file_comes_back_right_2027_01_01 import downloaded, opened, restored, units


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


@pytest.mark.parametrize("first, whole", [("Kwame", "Kwame Al-Sayed"), ("Al-Sayed", "Kwame Al-Sayed")])
def test_r2_7_a_name_marked_over_a_part_already_hidden_is_one_item(client, first, whole):
    """The screen shows the longer of two items that start together; the download had a code for each, without the space
    between them, and Restore names wrote "KwameKwame Al-Sayed"."""
    url = opened(client, "note.txt", f"Seen with {whole} about the plan.".encode())
    unit = units(client, url)[0]
    for words in (first, whole):
        start = unit["original"].index(words)
        client.post(url + "/findings", json={"unit_id": unit["unit_id"], "start": start, "end": start + len(words),
                                             "category": "PERSON"})
    shared = downloaded(client, url, "txt").decode()
    assert shared.count("[") == 1, shared
    assert restored(client, "note.txt", shared.encode()).decode() == f"Seen with {whole} about the plan.\n"


@pytest.mark.parametrize("name", ["Tomasz Van der Berg", "Joost Van den Heuvel"])
def test_r7_2_a_name_found_in_two_pieces_is_given_back_once(client, name):
    """The check found "Tomasz Van" and, from the name elsewhere in the file, "Berg": two codes for one person, side by
    side, each given back as the full name."""
    text = f"{{\"patient\": {{\"name\": \"{name}\"}}, \"note\": \"Patient: {name}   MRN: 7351837\"}}"
    url = opened(client, "record.json", text.encode())
    shared = downloaded(client, url, "json").decode()
    assert shared.count("[PATIENT-") == 2 and "Patient: [PATIENT-" in shared, shared
    assert json.loads(restored(client, "record.json", shared.encode())) == json.loads(text)


def test_r2_7_a_mark_over_a_kept_word_or_a_wording_hides_all_of_it(client):
    """The newest decision counts: a word inside a kept item, or next to a wording, was marked and stayed as it was."""
    url = opened(client, "note.txt", b"Patient: Kwame Al-Sayed\n\nHeart rate 72. Brown sputum.")
    first, second = units(client, url)

    def mark(unit, words, category="PERSON"):
        start = unit["original"].index(words)
        answer = client.post(url + "/findings", json={"unit_id": unit["unit_id"], "start": start, "end": start + len(words),
                                                      "category": category})
        assert answer.status_code == 200

    kept = first["highlights_original"][0]["finding_id"]
    assert client.post(f"{url}/findings/{kept}", json={"action": "keep"}).status_code == 200
    mark(first, "Al-Sayed")
    start = second["original"].index("Brown")
    client.post(url + "/edits", json={"unit_id": second["unit_id"], "start": start, "end": start + 5, "text": "Dark"})
    mark(second, "Brown sputum", "ID")
    first, second = units(client, url)
    assert "Al-Sayed" not in first["redacted"] and first["redacted"].count("[") == 1
    assert second["redacted"].startswith("Heart rate 72. [ID-") and second["redacted"].endswith("].")
    assert downloaded(client, url, "txt").decode() == f"{first['redacted']}\n\n{second['redacted']}\n"


def test_r2_7_taking_a_mark_back_shows_nothing_else(client):
    """Undo of any marked name also took away items found by a name the reviewer shows as written: "Chris" stood in the
    shared text afterwards, and nobody had decided that."""
    url = opened(client, "note.txt", b"Patient: Chris Lee  MRN: 4482913\n\nPain 4/10. Chris will return.\n\nGonzalez-Chen syndrome?")
    found = units(client, url)
    name = next(h for h in found[0]["highlights_original"] if h["category"] == "PATIENT")
    assert client.post(f"{url}/findings/{name['finding_id']}", json={"action": "keep"}).status_code == 200
    before = [u["redacted"] for u in units(client, url)]
    assert "Chris" not in before[1]
    mark = {"unit_id": found[2]["unit_id"], "start": 0, "end": 13, "category": "PERSON"}
    assert client.post(url + "/findings", json=mark).status_code == 200
    added = next(h for h in units(client, url)[2]["highlights_original"] if h["status"] == "added_by_user")
    assert client.post(f"{url}/findings/{added['finding_id']}", json={"action": "undo"}).status_code == 200
    assert [u["redacted"] for u in units(client, url)] == before


def test_r7_2_a_name_whose_line_ends_inside_it_is_given_back_once(client):
    """Typed letters and PDF pages break lines inside names: a code stood at the end of one line and the same code at the
    start of the next, and the restored file had the whole name in both."""
    url = opened(client, "note.txt", b"Patient: Fatima Al-Sayed  MRN: 4482913\n\nToday Fatima\nAl-Sayed reports less pain.\n\n"
                                     b"Fatima Al-Sayed\nFatima Al-Sayed")
    shared = downloaded(client, url, "txt")
    assert [line.count("[PATIENT-") for line in shared.decode().splitlines() if line] == [1, 1, 1, 1]
    assert restored(client, "note.txt", shared).decode() == (
        "Patient: Fatima Al-Sayed  MRN: 4482913\n\nToday Fatima Al-Sayed reports less pain.\n\nFatima Al-Sayed\nFatima Al-Sayed\n")
