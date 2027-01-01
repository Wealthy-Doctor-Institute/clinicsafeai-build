"""A step of a review that the vault could not save (a full disk, a file another program holds) is not half done: the next
step starts from what the screen shows (bug hunt of 2027-01-01). Invented people only."""

import pytest

from app.engine.main import default_registry

from .test_file_comes_back_right_2027_01_01 import downloaded, opened, units


@pytest.fixture()
def client(make_client):
    return make_client(registry=default_registry())


@pytest.fixture()
def broken(vault, monkeypatch):
    """While `broken["now"]` is set, the vault saves nothing."""
    state, real = {"now": False}, vault.token_for

    def token_for(*args, **kw):
        if state["now"]:
            raise OSError(28, "No space left on device")
        return real(*args, **kw)

    monkeypatch.setattr(vault, "token_for", token_for)
    return state


def added(unit):
    return next(h["finding_id"] for h in unit["highlights_original"] if h["status"] == "added_by_user")


def test_d46_wording_stays_when_taking_it_back_failed(client, broken):
    """Its text was forgotten before the vault was asked: after the next step the sentence was empty there, on the screen
    and in the download."""
    url = opened(client, "note.txt", b"Patient: Maria Gonzalez  MRN: 4482913\nPrivate remark about the visit.")
    unit = units(client, url)[0]
    start = unit["original"].index("Private remark")
    edit = {"unit_id": unit["unit_id"], "start": start, "end": start + 14, "text": "A note"}
    assert client.post(url + "/edits", json=edit).status_code == 200
    unit, broken["now"] = units(client, url)[0], True
    with pytest.raises(OSError):
        client.app.state.service.resolve_finding(url.rsplit("/", 1)[-1], added(unit), "undo", {})
    broken["now"] = False
    assert units(client, url)[0] == unit
    phone = {"unit_id": unit["unit_id"], "start": unit["original"].index("visit"), "end": unit["original"].index("visit") + 5,
             "category": "ID"}
    assert client.post(url + "/findings", json=phone).status_code == 200
    assert "A note about the [ID-" in units(client, url)[0]["redacted"]
    assert "A note about the [ID-" in downloaded(client, url, "txt").decode()
