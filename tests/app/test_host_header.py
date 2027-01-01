"""F-32: only a Host header that names this computer is answered; a malformed one is not taken for it."""

import pytest
from deid import audit

BAD = ["[", "[::1", "[::1]", "a@127.0.0.1", "127.0.0.1@evil.example", "evil.example", "127.0.0.1.evil.example",
       "127.0.0.1:80x", "127.0.0.1:1:2", "127.0.0.1/..", "127.0.0.1 evil.example", "LOCALHOST.", "", ":80",
       "127.0.0.1#a", "127.0.0.1?a", "localhost,evil.example"]
GOOD = ["127.0.0.1", "127.0.0.1:51823", "localhost", "localhost:1"]
HEADERS = ("cache-control", "x-content-type-options", "referrer-policy", "x-frame-options", "content-security-policy")


@pytest.fixture()
def events(monkeypatch):
    seen = []
    monkeypatch.setattr(audit, "event", lambda name, **fields: seen.append((name, fields.get("reason"))))
    return seen


@pytest.mark.parametrize("host", BAD)
@pytest.mark.parametrize("path", ["/", "/v1/health"])
def test_f32_a_bad_host_is_refused(make_client, events, tmp_path, path, host):
    (tmp_path / "index.html").write_text("<p>screen</p>")
    client = make_client(ui_dir=tmp_path)
    answer = client.get(path, headers={"Host": host})
    assert answer.status_code == 400 and answer.json()["code"] == "bad_host"
    assert all(name in answer.headers for name in HEADERS)
    assert [reason for _, reason in events] == ["bad_host"]


@pytest.mark.parametrize("host", GOOD)
def test_f32_this_computer_is_answered(make_client, events, tmp_path, host):
    (tmp_path / "index.html").write_text("<p>screen</p>")
    client = make_client(ui_dir=tmp_path)
    assert client.get("/", headers={"Host": host}).status_code == 200
    assert client.get("/v1/health", headers={"Host": host}).status_code == 200
