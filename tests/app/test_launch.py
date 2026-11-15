"""Browser launch and the encrypted vault at start-up (R1.2, R7.1, R7.3, R7.5; CLAUDE.md invariants 4, 10).

Until contract v0.2.0 adds the vault routes, the vault is set up and unlocked in the terminal:
`python -m app.engine setup` once, then `python -m app.engine --ui` asks for the PIN and serves the
review screen to the local browser. Synthetic data only.
"""

import io
import json

import pytest
from starlette.testclient import TestClient

from app.engine import launch
from app.engine.main import create_app
from deid.engine import ClinicPrivacyEngine
from deid.vault import InMemoryTokenVault
from deid.vault.keys import MemoryKeyStore

from .conftest import NOTE, PIN, TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

GOOD_PIN = "246813"


@pytest.fixture()
def ui_dir(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>ClinicSafeAI</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log('ui')", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the build", encoding="utf-8")
    return dist


def ui_client(ui_dir, with_token=False):
    from app.engine.registry import Registry
    vault = InMemoryTokenVault()
    registry = Registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    app = create_app(engine=engine, vault=vault, registry=registry, token=TOKEN,
                     pin_check=lambda p: p == PIN, ui_dir=ui_dir)
    headers = {"Authorization": f"Bearer {TOKEN}"} if with_token else {}
    return TestClient(app, base_url="http://127.0.0.1", headers=headers)


# -- review screen served to the local browser ---------------------------------------------------
def test_the_review_screen_loads_without_the_token_but_the_api_still_needs_it(ui_dir):
    c = ui_client(ui_dir)
    page = c.get("/")
    assert page.status_code == 200 and "ClinicSafeAI" in page.text
    assert c.get("/assets/app.js").status_code == 200
    assert c.get("/v1/jobs/x").status_code == 401
    assert c.post("/v1/restore", json={"text": "x", "pin": PIN}).status_code == 401


def test_the_review_screen_is_locked_down(ui_dir):
    page = ui_client(ui_dir).get("/")
    csp = page.headers["content-security-policy"]
    for rule in ("default-src 'self'", "connect-src 'self'", "frame-ancestors 'none'", "object-src 'none'"):
        assert rule in csp
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ["/../secret.txt", "/%2e%2e/secret.txt", "/assets/../../secret.txt"])
def test_files_outside_the_build_are_never_served(ui_dir, path):
    assert ui_client(ui_dir).get(path).status_code in (401, 404)


def test_only_get_is_allowed_outside_the_api(ui_dir):
    assert ui_client(ui_dir).post("/", content=b"x").status_code in (401, 405)


def test_requests_for_another_host_are_refused_even_for_the_screen(ui_dir):
    c = ui_client(ui_dir)
    assert c.get("/", headers={"host": "evil.example"}).status_code == 400


def test_without_a_build_there_is_no_screen_and_nothing_outside_the_api(make_client):
    c = make_client()
    assert c.get("/").status_code in (401, 404)


def test_the_api_works_from_the_served_screen(ui_dir):
    c = ui_client(ui_dir, with_token=True)
    job = upload(c).json()
    assert c.get(f"/v1/jobs/{job['job_id']}/view").status_code == 200


def test_static_files_write_no_audit_event_but_api_calls_do(ui_dir, monkeypatch):
    events = []
    monkeypatch.setattr("deid.audit.event", lambda name, **fields: events.append(name))
    c = ui_client(ui_dir)
    c.get("/")
    c.get("/assets/app.js")
    assert events == []
    c.get("/v1/jobs/x")
    assert events == ["access_denied"]


def test_r1_2_browser_address_carries_the_token_in_the_fragment_only():
    url = launch.browser_url(51234, "tok-123")
    assert url == "http://127.0.0.1:51234/#token=tok-123"
    assert "?" not in url                     # a query string would reach the server and its logs


# -- the vault at start-up ------------------------------------------------------------------------
def test_r7_5_setup_creates_the_vault_and_shows_the_recovery_passphrase_once(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    answers = iter([GOOD_PIN, GOOD_PIN, "365"])
    out = io.StringIO()
    launch.setup(path, store, ask=lambda prompt, secret: next(answers), out=out)
    text = out.getvalue()
    assert path.exists() and (tmp_path / "vault.db.recovery").exists()
    passphrase = [line for line in text.splitlines() if line.startswith("    ")][0].strip()
    assert len(passphrase.split("-")) >= 6 or len(passphrase) >= 24
    assert GOOD_PIN not in text


def test_setup_refuses_mismatched_pins_and_an_existing_vault(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    with pytest.raises(SystemExit):
        launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, "999999", "30"]): next(a), out=io.StringIO())
    assert not path.exists()
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    with pytest.raises(SystemExit):
        launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())


@pytest.mark.parametrize("days", ["0", "-5", "abc", ""])
def test_setup_requires_a_retention_period(tmp_path, days):
    with pytest.raises(SystemExit):
        launch.setup(tmp_path / "vault.db", MemoryKeyStore(),
                     ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, days]): next(a), out=io.StringIO())
    assert not (tmp_path / "vault.db").exists()


def test_r7_3_unlock_opens_the_vault_with_the_pin_and_gives_restore_a_pin_check(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    vault, pin_check = launch.unlock(path, store, ask=lambda p, s: GOOD_PIN, out=io.StringIO())
    token = vault.token_for("PATIENT", "Maria Gonzalez", "job-1")
    assert vault.restore(f"Plan for {token}.")[0] == "Plan for Maria Gonzalez."
    assert pin_check(GOOD_PIN) is True and pin_check("000000") is False
    vault.close()


def test_unlock_gives_three_tries_then_stops(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    asked = []
    with pytest.raises(SystemExit):
        launch.unlock(path, store, ask=lambda p, s: asked.append(p) or "000000", out=io.StringIO())
    assert len(asked) == 3


def test_tokens_survive_a_restart(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    vault, _ = launch.unlock(path, store, ask=lambda p, s: GOOD_PIN, out=io.StringIO())
    token = vault.token_for("PATIENT", "Maria Gonzalez", "job-1")
    vault.close()
    vault, _ = launch.unlock(path, store, ask=lambda p, s: GOOD_PIN, out=io.StringIO())
    assert vault.token_for("PATIENT", "maria gonzalez", "job-2") == token
    vault.close()


def test_a_pin_check_during_a_lock_is_a_refusal_not_an_error(tmp_path):
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    vault, pin_check = launch.unlock(path, store, ask=lambda p, s: GOOD_PIN, out=io.StringIO())
    for _ in range(6):
        assert pin_check("000000") is False
    assert pin_check(GOOD_PIN) is False          # locked for five minutes after five wrong PINs
    vault.close()


def test_restore_through_the_api_with_the_real_vault(tmp_path):
    from app.engine.registry import Registry
    store, path = MemoryKeyStore(), tmp_path / "vault.db"
    launch.setup(path, store, ask=lambda p, s, a=iter([GOOD_PIN, GOOD_PIN, "30"]): next(a), out=io.StringIO())
    vault, pin_check = launch.unlock(path, store, ask=lambda p, s: GOOD_PIN, out=io.StringIO())
    registry = Registry()
    registry.register(ReferenceTxtAdapter())
    registry.writer = ReferenceWriter()
    engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    c = TestClient(create_app(engine=engine, vault=vault, registry=registry, token=TOKEN, pin_check=pin_check),
                   base_url="http://127.0.0.1", headers={"Authorization": f"Bearer {TOKEN}"})
    job = upload(c, NOTE).json()
    view = c.get(f"/v1/jobs/{job['job_id']}/view").json()
    token = next(u["redacted"] for u in view["units"] if "[PATIENT-" in u["redacted"]).split("[PATIENT-")[1][:6]
    r = c.post("/v1/restore", json={"text": f"Plan for [PATIENT-{token}].", "pin": GOOD_PIN})
    assert r.status_code == 200 and r.json()["text"] == "Plan for Maria Gonzalez."
    assert c.post("/v1/restore", json={"text": "x", "pin": "000000"}).status_code == 403
    vault.close()


def test_default_vault_location_is_per_user_and_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path))
    assert launch.vault_path() == tmp_path / "vault.db"


def test_ui_launch_line_goes_to_stderr_and_the_handshake_stays_one_json_line():
    out, err = io.StringIO(), io.StringIO()
    launch.announce(port=50000, token="tok", out=out, err=err, ui=True, open_browser=False)
    lines = out.getvalue().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["clinicsafeai_engine"]["port"] == 50000
    assert "http://127.0.0.1:50000/#token=tok" in err.getvalue()
