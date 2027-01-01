"""The app window (app/launcher/native.py, D-35; R1.1, R1.2; invariant 9). A stand-in for pywebview
is used, so no window opens. Synthetic data only."""

import base64
import json
import re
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
        self.drop_events = False
        self.page_has_save = False               # pywebview's own api stays empty under the policy
        self.events = types.SimpleNamespace(closed=FakeEvent(), loaded=FakeEvent())

    def load_url(self, url):
        self.loaded.append(url)
        self.page_has_save = False               # a new page
        for handler in self.events.loaded:
            handler()

    def load_html(self, page):
        self.loaded.append(page)

    def evaluate_js(self, script):
        # pywebview wraps this call in eval(); the screen's content security policy forbids eval,
        # so in the real window it fails. The app must never depend on it (D-40).
        raise RuntimeError("EvalError: 'unsafe-eval' is not an allowed source of script")

    def run_js(self, script):
        """Runs the script as it is. Answers as WebView2 does: the value as JSON text."""
        self.scripts.append(script)
        if "querySelector('h1')" in script:
            return json.dumps("Set up ClinicSafeAI")
        if "navigator.clipboard" in script:
            return json.dumps("clipboard")
        if "p.api.save_file = function" in script:              # the window gives the page its function
            self.page_has_save = True
            return json.dumps("ready")
        if "typeof window.pywebview" in script:
            return json.dumps("ready" if self.page_has_save else "")
        if "pywebview.api.save_file" in script:                 # the page calls the bridge
            if not self.page_has_save:
                raise RuntimeError("TypeError: window.pywebview.api.save_file is not a function")
            ticket = re.search(r"'(probe-[0-9a-f]+)'", script).group(1)
            name = re.search(r"save_file\('([^']*)'", script).group(1)
            self.kw["js_api"].save_file(name, "eA==", ticket)
            return json.dumps("started")
        if "__csaProbe" in script:
            sent = [s for s in self.scripts if "clinicsafeai-saved" in s and "dispatchEvent" in s]
            if not sent or self.drop_events:
                return json.dumps("")
            detail = re.search(r"detail: (\{.*?\})\}\)\)", sent[-1]).group(1)
            return json.dumps(detail)
        return None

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

    def wait_ready(self):
        pass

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


def test_d58_models_that_cannot_be_used_stop_the_screen_that_is_already_open(fake_webview, monkeypatch):
    """The PIN screen shows while the models are checked: a file that is not as delivered closes it."""
    class Failing(FakeDesk):
        def wait_ready(self):
            raise StartError("ClinicSafeAI's files are damaged. Install it again.", 5)
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: Failing())
    assert native.run_native() == 5
    screen, stopped = fake_webview.windows[0].loaded
    assert screen.startswith("http://127.0.0.1") and "Install it again." in stopped and "card stop" in stopped


def test_the_window_self_test_checks_the_screen_and_the_bridge(fake_webview, monkeypatch, capsys):
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: FakeDesk())
    assert native.run_native(self_test=True) == 0
    err = capsys.readouterr().err
    assert "ok   native window shows the review screen" in err and "ok   save bridge refuses" in err
    assert "ok   the page reaches the save bridge and gets its answer" in err
    assert "ok   the page can copy text" in err


def test_d40_the_window_self_test_fails_when_the_answer_never_reaches_the_page(fake_webview, monkeypatch, capsys):
    """The download in the app window: the page asks the bridge to save and must hear back. A
    window where the answer is lost leaves the physician with a download that never finishes."""
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: FakeDesk())
    monkeypatch.setattr(native, "ROUND_TRIP_SECONDS", 0.2)
    original = fake_webview.create_window

    def create_window(title, **kw):
        window = original(title, **kw)
        window.drop_events = True
        return window

    fake_webview.create_window = create_window
    assert native.run_native(self_test=True) == 1
    assert "FAIL the page reaches the save bridge and gets its answer" in capsys.readouterr().err


def test_d40_the_window_gives_each_page_its_save_function(fake_webview, monkeypatch):
    """pywebview builds window.pywebview.api.* with `new Function`, which the screen's content
    security policy refuses, so the page has no save function and its download is dropped. The
    window defines the function itself on every page load, as plain script, on the library's
    message channel."""
    monkeypatch.setattr(native, "prepare", lambda rules_only, status: FakeDesk())
    assert native.run_native() == 0
    window = fake_webview.windows[0]
    injected = [s for s in window.scripts if "p.api.save_file = function" in s]
    assert len(injected) == 1 and injected[0] == native.BRIDGE_SCRIPT
    assert "_jsApiCallback('save_file', [name, data, ticket]" in native.BRIDGE_SCRIPT
    assert "eval" not in native.BRIDGE_SCRIPT and "new Function" not in native.BRIDGE_SCRIPT


def test_d40_the_bridge_answers_the_page_with_an_event_not_through_eval(tmp_path):
    """pywebview returns a bridge call's value with evaluate_js, which is eval() in the page: the
    screen's content security policy (script-src 'self') blocks it in WebView2 and WKWebView. The
    answer is sent as an event, run as plain script, and carries the page's ticket."""
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    name = "deidentified_2026-11-27_0001.pdf"
    bridge._window.dialog_answer = str(tmp_path / name)
    assert bridge.save_file(name, base64.b64encode(b"approved bytes").decode(), "save-17-2") == {"saved": True}
    script = bridge._window.scripts[-1]
    assert script == ("window.dispatchEvent(new CustomEvent('clinicsafeai-saved', "
                      '{detail: {"saved": true, "ticket": "save-17-2"}}))')
    assert "eval" not in script and name not in script and str(tmp_path) not in script   # no path, no name


@pytest.mark.parametrize("ticket", ["x'));alert(1);//", "a" * 65, "", 7, ["save-1-1"]])
def test_d40_a_ticket_that_is_not_a_plain_code_is_never_put_in_a_script(tmp_path, ticket):
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    name = "deidentified_2026-11-27_0001.pdf"
    bridge._window.dialog_answer = str(tmp_path / name)
    assert bridge.save_file(name, "eA==", ticket) == {"saved": False, "error": "refused"}
    assert bridge._window.scripts == [] and not (tmp_path / name).exists()


def test_d40_the_window_never_uses_the_eval_based_call():
    source = (native.__file__ and open(native.__file__, encoding="utf-8").read())
    assert ".evaluate_js(" not in source


@pytest.mark.parametrize("name", ["deidentified_2026-11-25_0001.docx", "report_2026-11-25_0002.pdf",
                                  "audit_2026-11-25_0003.json", "deidentified_2026-11-25_0004.xlsx",
                                  "restored_2027-01-01_0001.docx", "original_2027-01-01_0001.xlsx"])
def test_invariant_9_the_bridge_saves_neutral_names_where_the_physician_chooses(tmp_path, name):
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(tmp_path / name)
    assert bridge.save_file(name, base64.b64encode(b"approved bytes").decode()) == {"saved": True}
    assert (tmp_path / name).read_bytes() == b"approved bytes"
    assert bridge._window.dialog[1] == name


@pytest.mark.parametrize("name", ["gonzalez_maria.docx", "deidentified_2026-11-25_0001.exe", "../x.txt",
                                  "deidentified_2026-11-25_0001.docx/../../evil", "", None])
def test_invariant_9_the_bridge_refuses_any_other_name(tmp_path, name):
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(tmp_path / "out")
    assert bridge.save_file(name, base64.b64encode(b"x").decode())["error"] == "refused"
    assert not (tmp_path / "out").exists()


def test_the_bridge_refuses_bad_data_and_respects_a_cancelled_dialog(tmp_path):
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    assert bridge.save_file("report_2026-11-25_0001.pdf", "not base64!")["error"] == "refused"
    bridge._window.dialog_answer = None                                   # the physician pressed Cancel
    assert bridge.save_file("report_2026-11-25_0001.pdf", base64.b64encode(b"x").decode()) == {"saved": False}


def test_r5_3_a_disk_without_room_keeps_the_file_that_was_there(tmp_path, monkeypatch):
    """A save over an older file emptied it before the disk turned out to be full: both were lost."""
    name, old = "restored_2026-11-25_0001.docx", tmp_path / "letter.docx"
    old.write_bytes(b"of yesterday")
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(old)
    monkeypatch.setattr(native.shutil, "disk_usage", lambda folder: types.SimpleNamespace(free=10))
    assert bridge.save_file(name, base64.b64encode(b"x" * 1000).decode()) == {"saved": False, "error": "write_failed"}
    assert old.read_bytes() == b"of yesterday"
    assert bridge.save_file(name, base64.b64encode(b"x" * 20).decode()) == {"saved": True}        # the old one makes room


def test_sec_4_a_save_that_was_cut_off_leaves_no_half_file(tmp_path):
    """The screen says that the file could not be saved; a part of a patient's letter stayed on the disk or stick all the same."""
    resource = pytest.importorskip("resource")                            # a limit of the system in place of a full disk
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(tmp_path / "letter.docx")
    before = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (1000, before[1]))
    try:
        answer = bridge.save_file("original_2026-11-25_0001.docx", base64.b64encode(b"x" * 5000).decode())
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, before)
    assert answer == {"saved": False, "error": "write_failed"} and list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("typed, written", [
    ("Gonzalez letter", "Gonzalez letter.docx"), ("Letter to Dr. Lee", "Letter to Dr. Lee.docx"), ("J.Smith", "J.Smith.docx"),
    ("letter.docx", "letter.docx"), ("letter.DOCX", "letter.DOCX"), ("letter.txt", "letter.txt")])
def test_r5_3_a_name_typed_without_its_type_gets_it(tmp_path, typed, written):
    """Typed over the proposed name in the "Save as" dialog, as people do: Windows cannot open a file called "Gonzalez letter"."""
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(tmp_path / typed)
    assert bridge.save_file("original_2026-11-25_0001.docx", "eA==") == {"saved": True}
    assert [p.name for p in tmp_path.iterdir()] == [written]


def test_r5_3_a_name_typed_without_its_type_never_replaces_a_file_nobody_was_asked_about(tmp_path):
    (tmp_path / "letter.docx").write_bytes(b"of yesterday")
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    bridge._window.dialog_answer = str(tmp_path / "letter")
    assert bridge.save_file("original_2026-11-25_0001.docx", "eA==") == {"saved": True}
    assert (tmp_path / "letter.docx").read_bytes() == b"of yesterday" and (tmp_path / "letter").read_bytes() == b"x"


def test_d40_the_app_opens_its_own_window_and_never_sends_the_doctor_to_a_browser(monkeypatch):
    """R1.1, D-40: the app is its own window. When the window cannot start, the doctor gets a plain
    message, not the review screen in a web browser. `--browser` stays a developer option."""
    calls, shown = [], []
    monkeypatch.setattr(native, "available", lambda: True)
    monkeypatch.setattr(native, "run_native", lambda **kw: calls.append("native") or 0)
    monkeypatch.setattr(core, "show_window_problem", shown.append)
    window_module = types.ModuleType("app.launcher.window")       # the Tk launcher, without Tk
    window_module.run_window = lambda **kw: calls.append("browser") or 0
    monkeypatch.setitem(sys.modules, "app.launcher.window", window_module)
    monkeypatch.delenv("CLINICSAFEAI_BROWSER", raising=False)
    assert core.main([]) == 0 and calls == ["native"] and shown == []

    def no_webview(**kw):
        raise RuntimeError("WebView2RuntimeNotFound")
    monkeypatch.setattr(native, "run_native", no_webview)
    assert core.main([]) == 7 and "browser" not in calls and len(shown) == 1
    monkeypatch.setattr(native, "available", lambda: False)
    assert core.main([]) == 7 and "browser" not in calls and len(shown) == 2
    assert "WebView2" in shown[0] or "window" in shown[0]
    assert core.main(["--browser"]) == 0 and calls[-1] == "browser"       # developers only


# --- the check inside the window (app/launcher/window_check.py, D-40) -----------------------------

class FlowPage:
    """Stands in for the screen: answers every step, and on Download asks the bridge where to save
    and writes `content` there, as the page and the bridge do together in the real window."""

    def __init__(self, bridge, content, saves=True):
        self.bridge, self.content, self.saves = bridge, content, saves
        self.scripts = []

    def __call__(self, window, script):
        self.scripts.append(script)
        if '"Download for AI"' in script:
            target = self.bridge._ask("deidentified_2026-11-27_0001.txt")
            if target and self.saves:
                with open(target, "w", encoding="utf-8") as out:
                    out.write(self.content)
            return "ok"
        if '"Export audit report"' in script:
            with open(self.bridge._ask("audit_2026-11-27_0001.json"), "w", encoding="utf-8") as out:
                out.write("{}")
        if "__csa.badge()" in script:
            return "Approved" if any('"Approve"' in s for s in self.scripts) else "Ready to share"
        if '"Not saved"' in script:
            return "ok" if self.bridge._ask("x") is None else ""
        return "ok"


def _flow(content, saves=True):
    from app.launcher import window_check

    bridge = native.Bridge()
    bridge._window = FakeWindow()
    real = bridge._ask
    page = FlowPage(bridge, content, saves)
    results = window_check.run_flow(FakeWindow(), bridge, page, step_seconds=0.3)
    assert bridge._ask == real                                    # the real dialog is put back
    return results, page


def test_d40_the_window_check_takes_a_synthetic_note_from_set_up_to_a_saved_download():
    results, page = _flow("Patient: [PATIENT-ABC123]  MRN: [MRN-DEF456]\nSeen for gout.\n")
    assert [ok for _, ok in results] == [True] * 7, results
    assert results[3][0] == "window: Download asks where to save and the screen says it was saved"
    typed = [s for s in page.scripts if "__csa.type(" in s]
    assert any("Rosa Delgado" in s for s in typed)                # the synthetic note, nothing else


def test_d40_the_window_check_fails_when_an_identifier_is_in_the_saved_file():
    results, _ = _flow("Patient: Rosa Delgado  MRN: [MRN-DEF456]\n")
    assert results[-1] == ("window: the saved file has codes in place of the identifiers", False)


def test_d40_the_window_check_fails_when_the_download_never_reaches_the_disk():
    """What the app window did before D-40: the screen said "Saved" and no file was written."""
    results, _ = _flow("unused", saves=False)
    assert results[-1] == ("window: the saved file has codes in place of the identifiers", False)


def test_d40_the_window_check_runs_only_where_the_caller_says(fake_webview, monkeypatch):
    from app.launcher import window_check

    monkeypatch.setattr(native, "prepare", lambda rules_only, status: FakeDesk())
    called = []
    monkeypatch.setattr(window_check, "run_flow", lambda *a, **k: called.append(1) or [("window: x", True)])
    assert native.run_native(self_test=True) == 0 and called == []          # a physician's computer
    assert native.run_native(self_test=True, flow=True) == 0 and called == [1]   # the build workflow


def test_d40_a_window_script_whose_answer_never_comes_does_not_hold_the_app(monkeypatch):
    """pywebview waits for WebView2's answer to a script with no time limit. An answer that is
    lost (the page was replaced, or the window closed) would block the caller for ever, and a
    blocked thread keeps the app running after its window has closed."""
    import threading
    import time

    monkeypatch.setattr(native, "RUN_JS_SECONDS", 0.2)

    class Stuck:
        def run_js(self, script):
            threading.Event().wait()

    began = time.monotonic()
    assert native._run(Stuck(), "1") is None
    assert time.monotonic() - began < 2


def test_d40_a_window_script_answer_is_passed_back():
    class Answers:
        def run_js(self, script):
            return '"ready"'

    assert native._run(Answers(), "x") == '"ready"' and native._page_text(Answers(), "x") == "ready"


def test_d40_the_app_ends_once_its_window_has_closed(monkeypatch):
    """The window library can leave a thread waiting on a web view that is gone (D-40). When the
    window has closed and the engine has stopped, the program ends with main()'s exit code."""
    from app.launcher import core, entry

    monkeypatch.setattr(core, "main", lambda: 3)
    ended = []
    monkeypatch.setattr(entry.os, "_exit", lambda code: ended.append(code))
    entry.start()
    assert ended == [3]


def test_d40_the_window_waits_for_the_engine_to_stop_before_it_returns(fake_webview, monkeypatch):
    """The engine runs in its own process (D-40): when the window closes, the app ends only after
    the engine has stopped and locked the vault, even when two stops race."""
    import threading
    import time

    stopped = threading.Event()

    class SlowDesk(FakeDesk):
        def stop(self):
            time.sleep(0.3)
            stopped.set()

    monkeypatch.setattr(native, "prepare", lambda rules_only, status: SlowDesk())
    assert native.run_native() == 0
    assert stopped.is_set()


def test_d40_the_page_can_reach_save_file_and_nothing_else():
    """Found with a stack dump on Windows: pywebview walks every public attribute of the object it
    gives the page, and recurses into objects. The bridge held the window, so pywebview walked the
    window, its WinForms form and every .NET object behind it, holding Python for good: the window
    froze at "Starting..." (Not Responding). The bridge's only public name is save_file."""
    bridge = native.Bridge()
    bridge._window = FakeWindow()
    assert [name for name in dir(bridge) if not name.startswith("_")] == ["save_file"]
