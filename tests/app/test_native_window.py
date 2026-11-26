"""The app window (app/launcher/native.py, D-27; R1.1, R1.2; invariant 9). A stand-in for pywebview
is used, so no window opens. Synthetic data only."""

import base64
import sys
import types

import pytest

from app.engine.desktop import StartError
from app.launcher import core, native


class FakeEvent(list):
    def __iadd__(self, handler):
        self.append(handler)
        return self


class FakeWindow:
    def __init__(self, **kw):
        self.kw = kw
        self.loaded = []
        self.scripts = []
        self.destroyed = False
        self.dialog_answer = None
        self.events = types.SimpleNamespace(closed=FakeEvent())

    def load_url(self, url):
        self.loaded.append(url)

    def evaluate_js(self, script):
        self.scripts.append(script)
        return "Set up ClinicSafeAI" if "querySelector('h1')" in script else None

    def destroy(self):
        self.destroyed = True
        for handler in self.events.closed:
            handler()

    def create_file_dialog(self, kind, directory="", save_filename=""):
        self.dialog = (kind, save_filename)
        return self.dialog_answer


@pytest.fixture()
def fake_webview(monkeypatch):
    module = types.ModuleType("webview")
    module.windows = []
    module.started = {}
    module.FileDialog = types.SimpleNamespace(SAVE="save")

    def create_window(title, **kw):
        window = FakeWindow(title=title, **kw)
        module.windows.append(window)
        return window

    def start(func=None, **kw):
        module.started = kw
        func()
        for window in module.windows:
            if not window.destroyed:
                window.destroy()

    module.create_window = create_window
    module.start = start
    monkeypatch.setitem(sys.modules, "webview", module)
    return module


class FakeDesk:
    def __init__(self):
        self.stopped = 0

    def start(self, **kw):
        self.start_kw = kw
        return 5555

    def url(self):
        return "http://127.0.0.1:5555/#token=launch-token"

    def stop(self):
        self.stopped += 1


def test_d27_the_window_shows_the_screen_from_the_local_engine_in_private_mode(fake_webview, monkeypatch):
    desk = FakeDesk()
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: (status("Checking the models"), desk)[1])
    assert native.run_native() == 0
    window = fake_webview.windows[0]
    assert window.kw["title"] == "ClinicSafeAI" and isinstance(window.kw["js_api"], native.Bridge)
    assert window.kw["html"].startswith("<!DOCTYPE html>") and "token" not in window.kw["html"]
    assert window.loaded == [desk.url()]
    assert fake_webview.started["private_mode"] is True and fake_webview.started["debug"] is False
    assert desk.start_kw["open_browser"] is False and desk.start_kw["ui"] is False      # no token printed
    assert desk.stopped == 1                                                            # closing locks the vault
    assert any("Checking the models" in s for s in window.scripts)


def test_a_start_up_refusal_is_shown_in_the_window(fake_webview, monkeypatch):
    def refuse(rules_only, status):
        raise StartError("ClinicSafeAI can't start: turn on BitLocker.", 4)
    monkeypatch.setattr(native, "prepare", refuse)
    assert native.run_native() == 4
    window = fake_webview.windows[0]
    assert window.loaded == [] and any("BitLocker" in s and "stop" in s for s in window.scripts)


def test_the_window_self_test_checks_the_screen_and_the_bridge(fake_webview, monkeypatch, capsys):
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: FakeDesk())
    assert native.run_native(self_test=True) == 0
    err = capsys.readouterr().err
    assert "ok   native window shows the review screen" in err and "ok   save bridge refuses" in err


@pytest.mark.parametrize("name", ["deidentified_2026-11-25_0001.docx", "report_2026-11-25_0002.pdf",
                                  "audit_2026-11-25_0003.json", "deidentified_2026-11-25_0004.xlsx"])
def test_invariant_9_the_bridge_saves_neutral_names_where_the_physician_chooses(tmp_path, name):
    bridge = native.Bridge()
    bridge.window = FakeWindow()
    bridge.window.dialog_answer = str(tmp_path / name)
    assert bridge.save_file(name, base64.b64encode(b"approved bytes").decode()) == {"saved": True}
    assert (tmp_path / name).read_bytes() == b"approved bytes"
    assert bridge.window.dialog[1] == name


@pytest.mark.parametrize("name", ["gonzalez_maria.docx", "deidentified_2026-11-25_0001.exe", "../x.txt",
                                  "deidentified_2026-11-25_0001.docx/../../evil", "", None])
def test_invariant_9_the_bridge_refuses_any_other_name(tmp_path, name):
    bridge = native.Bridge()
    bridge.window = FakeWindow()
    bridge.window.dialog_answer = str(tmp_path / "out")
    assert bridge.save_file(name, base64.b64encode(b"x").decode())["error"] == "refused"
    assert not (tmp_path / "out").exists()


def test_the_bridge_refuses_bad_data_and_respects_a_cancelled_dialog(tmp_path):
    bridge = native.Bridge()
    bridge.window = FakeWindow()
    assert bridge.save_file("report_2026-11-25_0001.pdf", "not base64!")["error"] == "refused"
    bridge.window.dialog_answer = None                                   # the physician pressed Cancel
    assert bridge.save_file("report_2026-11-25_0001.pdf", base64.b64encode(b"x").decode()) == {"saved": False}


def test_r1_1_the_launcher_opens_the_window_and_falls_back_to_the_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(native, "available", lambda: True)
    monkeypatch.setattr(native, "run_native", lambda **kw: calls.append("native") or 0)
    window_module = types.ModuleType("app.launcher.window")       # the Tk launcher, without Tk
    window_module.run_window = lambda **kw: calls.append("browser") or 0
    monkeypatch.setitem(sys.modules, "app.launcher.window", window_module)
    monkeypatch.delenv("CLINICSAFEAI_BROWSER", raising=False)
    assert core.main([]) == 0 and calls == ["native"]
    assert core.main(["--browser"]) == 0 and calls[-1] == "browser"

    def no_webview(**kw):
        raise RuntimeError("WebView2RuntimeNotFound")
    monkeypatch.setattr(native, "run_native", no_webview)
    assert core.main([]) == 0 and calls[-1] == "browser"
    monkeypatch.setattr(native, "available", lambda: False)
    assert core.main([]) == 0 and calls[-1] == "browser"
