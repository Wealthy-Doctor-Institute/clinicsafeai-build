"""Browser launch and terminal setup of the vault (R1.2, R7.5; CLAUDE.md invariants 4, 10).

`python -m app.engine --ui` serves the review screen to this computer's browser with the vault
locked; the screen sets it up or unlocks it (tests/app/test_vault_api.py). `python -m app.engine
setup` is the terminal alternative for the first run. Synthetic data only.
"""

import io
import json

import pytest
from starlette.testclient import TestClient

from app.engine import launch
from app.engine.main import create_app
from deid.engine import ClinicPrivacyEngine
from contracts import VaultState
from deid.vault import InMemoryTokenVault
from tests.support.vaults import PASSWORD, DesktopVault
from deid.vault.keys import MemoryKeyStore

from .conftest import PIN, TOKEN, ReferenceTxtAdapter, ReferenceWriter, upload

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


# -- terminal setup ---------------------------------------------------------------------------------
def desktop(tmp_path, store=None):
    return DesktopVault(tmp_path / "vault.db", store or MemoryKeyStore())


def answers(*values):
    it = iter(values)
    return lambda prompt, secret: next(it)


def test_r7_5_setup_creates_the_vault_and_shows_the_recovery_passphrase_once(tmp_path):
    access, out = desktop(tmp_path), io.StringIO()
    launch.setup(access, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, GOOD_PIN, "365"), out=out)
    text = out.getvalue()
    assert (tmp_path / "vault.db").exists() and (tmp_path / "vault.db.recovery").exists()
    passphrase = [line for line in text.splitlines() if line.startswith("    ")][0].strip()
    assert len(passphrase) >= 24 and GOOD_PIN not in text and PASSWORD not in text
    assert access.state() is VaultState.LOCKED            # setup from the terminal leaves it locked


def test_setup_refuses_mismatched_pins_and_an_existing_vault(tmp_path):
    access = desktop(tmp_path)
    with pytest.raises(SystemExit):
        launch.setup(access, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, "999999", "30"), out=io.StringIO())
    assert access.state() is VaultState.NOT_SET_UP
    launch.setup(access, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, GOOD_PIN, "30"), out=io.StringIO())
    with pytest.raises(SystemExit):
        launch.setup(access, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, GOOD_PIN, "30"), out=io.StringIO())


@pytest.mark.parametrize("days", ["0", "-5", "abc", ""])
def test_setup_requires_a_retention_period(tmp_path, days):
    access = desktop(tmp_path)
    with pytest.raises(SystemExit):
        launch.setup(access, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, GOOD_PIN, days), out=io.StringIO())
    assert access.state() is VaultState.NOT_SET_UP


@pytest.mark.parametrize("given", [("short", "short"), (PASSWORD, "another one"), ("1234567890", "1234567890")])
def test_f08_setup_refuses_a_password_that_will_not_do(tmp_path, given):
    access = desktop(tmp_path)
    with pytest.raises(SystemExit):
        launch.setup(access, ask=answers(*given, GOOD_PIN, GOOD_PIN, "30"), out=io.StringIO())
    assert access.state() is VaultState.NOT_SET_UP


def test_setup_refuses_a_short_pin(tmp_path):
    access = desktop(tmp_path)
    with pytest.raises(SystemExit):
        launch.setup(access, ask=answers(PASSWORD, PASSWORD, "1234", "1234", "30"), out=io.StringIO())
    assert access.state() is VaultState.NOT_SET_UP


def test_tokens_survive_a_restart_of_the_engine(tmp_path):
    store = MemoryKeyStore()
    first = desktop(tmp_path, store)
    launch.setup(first, ask=answers(PASSWORD, PASSWORD, GOOD_PIN, GOOD_PIN, "30"), out=io.StringIO())
    first.unlock(GOOD_PIN)
    token = first.token_for("PATIENT", "Maria Gonzalez", "job-1")
    first.lock()
    restarted = desktop(tmp_path, store)                     # a new engine process, same computer
    assert restarted.state() is VaultState.LOCKED
    restarted.unlock(GOOD_PIN)
    assert restarted.token_for("PATIENT", "maria gonzalez", "job-2") == token
    restarted.lock()


def test_the_engine_starts_with_the_vault_locked_and_no_development_bypass():
    from app.engine.main import _arguments
    assert _arguments([]).command == "serve" and _arguments(["setup"]).command == "setup"
    with pytest.raises(SystemExit):
        _arguments(["--no-vault"])


def test_default_vault_location_is_per_user_and_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path))
    assert launch.vault_path() == tmp_path / "vault.db"


def test_ui_launch_line_goes_to_stderr_and_the_handshake_stays_one_json_line():
    out, err = io.StringIO(), io.StringIO()
    launch.announce(port=50000, token="tok", out=out, err=err, ui=True, open_browser=False)
    lines = out.getvalue().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["clinicsafeai_engine"]["port"] == 50000
    # SEC-5: a collected log (not a terminal) never holds the token-bearing address.
    assert "tok" not in err.getvalue().replace("token", "") and "#token=" not in err.getvalue()
    assert "http://127.0.0.1:50000/" in err.getvalue()


class _Tty(io.StringIO):
    def isatty(self):
        return True


def test_ui_address_with_token_only_in_an_interactive_terminal_when_no_browser_opened():
    out, err = io.StringIO(), _Tty()
    launch.announce(port=50000, token="tok-secret", out=out, err=err, ui=True, open_browser=False)
    assert "http://127.0.0.1:50000/#token=tok-secret" in err.getvalue()


def test_ui_address_has_no_token_after_the_browser_opened(monkeypatch):
    opened = []
    monkeypatch.setattr(launch.webbrowser, "open", lambda url: opened.append(url) or True)
    out, err = io.StringIO(), _Tty()
    launch.announce(port=50000, token="tok-secret", out=out, err=err, ui=True, open_browser=True)
    assert opened == ["http://127.0.0.1:50000/#token=tok-secret"]
    assert "tok-secret" not in err.getvalue()
