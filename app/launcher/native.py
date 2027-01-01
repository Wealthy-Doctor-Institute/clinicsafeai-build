"""The desktop window (D-35): ClinicSafeAI in a window of its own, not a browser tab.

pywebview shows the review screen in the system's own web view: WebView2 (Microsoft Edge) on
Windows, WKWebView on macOS. The window opens at once with a start-up page, the engine starts in
the background (disk check, key store), then the window loads the screen from
http://127.0.0.1:<port> with the per-launch token while the models are still being checked and loaded
(D-58); if a model cannot be verified, the screen gives way to the reason. Closing the window stops the engine and locks
the vault, as the Tk launcher did.

Nothing changes for privacy: the screen is the same page served by the same engine; the web view
runs in private mode (no cookies, cache or storage kept on disk); downloads go through one bridge
call, `save_file`, which opens the system "Save as" dialog and accepts only the engine's neutral
file names (invariant 9). No network library is used here (SEC-1).

If the web view cannot start (WebView2 missing on an old Windows, or pywebview not installed when
run from source), the launcher falls back to the Tk window that opens the browser (window.py).
"""

from __future__ import annotations

import base64
import binascii
import contextlib
import html
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
from pathlib import Path

from app.engine.desktop import StartError
from app.launcher.core import APP_NAME
from app.launcher.engine_process import EngineProcess


def prepare(rules_only: bool = False, status=lambda message: None) -> EngineProcess:
    """The engine for the window, in a process of its own (app/launcher/engine_process.py, D-40):
    this process shows the window and never loads the detectors."""
    return EngineProcess(rules_only=rules_only, status=status)

# The only names the engine or the clinic's server gives a file to be saved: a download, a report, an audit report, a restored file
# or a shared file's original (invariant 9).
NEUTRAL_NAME = re.compile(r"(?:deidentified|report|audit|restored|original)_\d{4}-\d{2}-\d{2}_\d{4}"
                          r"\.(?:txt|md|csv|docx|pdf|xlsx|json|png|jpg|tiff)")
HAS_TYPE = re.compile(r"\.(?:txt|md|csv|docx|pdf|xlsx|json|png|jpe?g|tiff?)", re.IGNORECASE)
MAX_SAVE_BYTES = 256 * 1024 * 1024
SAVED_EVENT = "clinicsafeai-saved"                       # the page listens for it (app/ui/src/desktop.ts)
TICKET = re.compile(r"[A-Za-z0-9-]{1,64}")               # the page's code for one save; goes into a script
ROUND_TRIP_SECONDS = 30.0
RUN_JS_SECONDS = 10.0                                    # one script in the page (see _run)

# The page's save function. pywebview would build window.pywebview.api.save_file with
# `new Function(...)`, and return its value with `eval(...)`; the review screen's content security
# policy (script-src 'self', no 'unsafe-eval') refuses both in WebView2 and WKWebView, which leaves
# the page with no way to save: the download would be dropped without a word. This script is run by
# the window on every page load instead (a script the window runs is not subject to the policy). It
# uses the library's own message channel to reach Bridge.save_file, and Bridge answers with an
# event. Checked in the real window by --self-test-window on every build (pywebview is pinned).
# What app/ui/src/clipboard.ts will use in this web view: the clipboard, or the older copy command.
CAN_COPY = ("(navigator.clipboard && typeof navigator.clipboard.writeText === 'function') ? 'clipboard' : "
            "((document.queryCommandSupported && document.queryCommandSupported('copy')) ? 'command' : '')")

# With it goes this: the side button of a mouse goes back in a web view as in a browser, here to the start-up page,
# which then says "Starting..." for ever in place of the open files. A browser keeps its own way back.
STAY_SCRIPT = """window.addEventListener('mouseup', function (e) { if (e.button > 2) { e.preventDefault(); } });
"""

BRIDGE_SCRIPT = STAY_SCRIPT + """(function () {
  var p = window.pywebview;
  if (!p || !p.api || typeof p._jsApiCallback !== 'function') { return ''; }
  if (p.platform === 'qtwebengine' && !p._QWebChannel && typeof QWebChannel === 'function' && window.qt) {
    new QWebChannel(window.qt.webChannelTransport, function (channel) { p._QWebChannel = channel; });
  }
  p.api.save_file = function (name, data, ticket) {
    // pywebview hands each call's return value to _returnValuesCallbacks[function][id] once the
    // call ends. The answer comes as the clinicsafeai-saved event, so this callback only ends it.
    var id = String(ticket);
    var back = p._returnValuesCallbacks = p._returnValuesCallbacks || {};
    (back.save_file = back.save_file || {})[id] = function () { delete back.save_file[id]; };
    p._jsApiCallback('save_file', [name, data, ticket], id);
  };
  return 'ready';
})()"""
GUI = {"win32": "edgechromium", "darwin": "cocoa"}
SIZE, LEAST = (1440, 920), (1080, 700)                   # of the window, as on a screen at 100 percent

SPLASH = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>ClinicSafeAI</title><style>
body{margin:0;height:100vh;display:grid;place-items:center;background:#f3f1ec;font:15px/1.5 -apple-system,
"Segoe UI",system-ui,sans-serif;color:#1d2b29}.card{background:#fff;border-radius:14px;padding:32px 36px;width:420px;
box-shadow:0 1px 2px rgba(0,0,0,.06),0 8px 28px rgba(0,0,0,.08)}h1{margin:0 0 4px;font-size:22px;color:#0b5f57}
p{margin:6px 0;color:#4a5b58}.bar{height:6px;border-radius:6px;background:#e0eeeb;overflow:hidden;margin-top:18px}
.bar span{display:block;height:100%;width:35%;background:#0b5f57;animation:m 1.4s ease-in-out infinite}
@keyframes m{0%{margin-left:-35%}100%{margin-left:100%}}.stop h1{color:#a23b2c}.stop .bar{display:none}</style></head>
<body><div class="card" id="card"><h1>ClinicSafeAI</h1><p id="status">Starting...</p>
<p style="font-size:13px">Runs on this computer only. Nothing is sent anywhere until you copy or download a checked file.</p>
<div class="bar"><span></span></div></div></body></html>"""


def _room() -> tuple[int, int] | None:
    """Windows: how much of the main screen a window can have, in the units of SIZE; None elsewhere, or when it is not told.
    On a laptop of 1920 by 1080 with everything shown at 150 percent it is 1280 by 672."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    try:
        user, area = ctypes.windll.user32, wintypes.RECT()
        user.SetProcessDPIAware()                        # as pywebview does a moment later, and before anything is measured
        if not user.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):       # SPI_GETWORKAREA: without the taskbar
            return None
        scale = user.GetDpiForSystem() / 96
        return int((area.right - area.left) / scale), int((area.bottom - area.top) / scale)
    except (OSError, AttributeError, ZeroDivisionError):  # an older Windows
        return None


def window_size(room: tuple[int, int] | None) -> dict:
    """
    A window that fits the screen: pywebview takes sizes as they are, and a window larger than the screen hides its
    lower buttons behind the taskbar and cannot be made smaller.

    Args:
        room (tuple[int, int] | None): As `_room`.

    Returns:
        dict: What `webview.create_window` is told. Maximized when the screen has no room for SIZE.
    """
    width, height = room or SIZE
    small = width < SIZE[0] or height < SIZE[1]
    return {"width": min(SIZE[0], width), "height": min(SIZE[1], height), "min_size": (min(LEAST[0], width), min(LEAST[1], height)),
            "maximized": small}


def available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:                                    # not installed, or no GUI library on this system
        return False
    return True


class Bridge:
    """Called from the page as window.pywebview.api.<method>. Holds no patient data.

    How the answer gets back to the page: pywebview returns a call's value by running
    `eval("...")` in the page (Window.evaluate_js). The review screen is served with
    `script-src 'self'` and no 'unsafe-eval' (app/engine/main.py), so WebView2 and WKWebView refuse
    that eval and the page would wait for ever. The page therefore sends a ticket with each call,
    and the answer is sent as an event with that ticket, run as plain script (Window.run_js), which
    the policy allows. The event carries the outcome only: never a name, a folder or any content."""

    def __init__(self) -> None:
        # Private names only (D-40): pywebview walks every public attribute of this object to offer
        # it to the page and recurses into objects. A public `window` made it walk the window, its
        # WinForms form and every .NET object behind it, which never ended and froze the window
        # at "Starting..." (Not Responding) on Windows. save_file is the one public name.
        self._window = None
        self._saved: list[str] = []                      # for the self-test: names only

    def save_file(self, name: str, data: str, ticket: str | None = None) -> dict:
        """Ask where to save an approved download (or a report) and write it there."""
        if ticket is not None and not (isinstance(ticket, str) and TICKET.fullmatch(ticket)):
            return {"saved": False, "error": "refused"}  # never placed in a script
        answer = self._save(name, data)
        if ticket is not None:
            _run(self._window, f"window.dispatchEvent(new CustomEvent('{SAVED_EVENT}', "
                              f"{{detail: {json.dumps({**answer, 'ticket': ticket}, sort_keys=True)}}}))")
        return answer

    def _save(self, name: str, data: str) -> dict:
        if not isinstance(name, str) or not NEUTRAL_NAME.fullmatch(name) or not isinstance(data, str):
            return {"saved": False, "error": "refused"}
        if len(data) > MAX_SAVE_BYTES * 4 // 3 + 4:
            return {"saved": False, "error": "too_large"}
        try:
            payload = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError):
            return {"saved": False, "error": "refused"}
        target = self._ask(name)
        if not target:
            return {"saved": False}                      # the physician closed the dialog
        try:
            _write(_with_type(Path(target), name), payload)
        except OSError:
            return {"saved": False, "error": "write_failed"}
        self._saved.append(name)
        return {"saved": True}

    def _ask(self, name: str) -> str | None:
        import webview

        save = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
        if save is None:
            save = webview.SAVE_DIALOG
        answer = self._window.create_file_dialog(save, directory=str(Path.home() / "Documents"), save_filename=name)
        if isinstance(answer, (list, tuple)):
            answer = answer[0] if answer else None
        return str(answer) if answer else None


def _with_type(chosen: Path, name: str) -> Path:
    """The chosen file, with the type of `name` when the person typed a name of their own without one: Windows could not open it."""
    whole = chosen.with_name(chosen.name + Path(name).suffix)
    return chosen if HAS_TYPE.fullmatch(chosen.suffix) or whole.exists() else whole      # nobody was asked about replacing that one


def _has_room(path: Path, size: int) -> bool:
    """Whether `size` bytes fit where `path` is, in place of the file that is there. True when the drive does not tell."""
    try:
        return shutil.disk_usage(path.parent).free + (path.stat().st_size if path.exists() else 0) >= size
    except OSError:
        return True


def _write(path: Path, payload: bytes) -> None:
    """Writes the chosen file, or raises OSError and leaves no part of it. Straight into it: the dialog gave the app this one file,
    and macOS may refuse another one beside it."""
    there = path.exists()
    if not _has_room(path, len(payload)):                # before the older file is emptied
        raise OSError("no room")
    try:
        path.write_bytes(payload)
    except OSError:
        if not there:
            with contextlib.suppress(OSError):
                path.unlink()
        raise


def _run(window, script: str):
    """Run a script in the page as it is. Never Window.evaluate_js: that wraps the script in eval(),
    which the review screen's content security policy forbids (see Bridge).

    pywebview waits for WebView2's answer with no time limit, and an answer can be lost (the page
    was being replaced, or the window closed). The call therefore runs in a background thread and
    is given up after RUN_JS_SECONDS (D-40): a lost answer can neither block the caller nor keep
    the app running after its window has closed."""
    answer: list = []

    def call() -> None:
        try:
            answer.append(window.run_js(script))
        except Exception:                                # the window is closing
            answer.append(None)

    worker = threading.Thread(target=call, name="csa-run-js", daemon=True)
    worker.start()
    worker.join(RUN_JS_SECONDS)
    return answer[0] if answer else None


def _page_text(window, script: str) -> str:
    """The text a script gives back. WebView2 answers with the value as JSON text, the others with
    the value itself."""
    value = _run(window, script)
    if isinstance(value, str) and len(value) >= 2 and value[0] == value[-1] == '"':
        try:
            value = json.loads(value)
        except ValueError:
            pass
    return value if isinstance(value, str) else ""


def _set_status(window, text: str, stopped: bool = False) -> None:
    _run(window, f"document.getElementById('status').textContent = {json.dumps(text)};"
                 + ("document.getElementById('card').className = 'card stop';" if stopped else ""))


def _stop_page(message: str) -> str:
    """The start-up page with the reason the app cannot go on, in place of the screen."""
    return SPLASH.replace("Starting...", html.escape(message)).replace('class="card"', 'class="card stop"')


def run_native(rules_only: bool = False, close_after: float | None = None, self_test: bool = False,
               report=None, flow: bool = False, invitation: str | None = None) -> int:
    """Open the window, start the engine, show the screen. Returns the exit code; raises
    RuntimeError if the web view cannot start, so the caller can fall back to the browser."""
    import webview

    bridge = Bridge()
    window = webview.create_window(APP_NAME, html=SPLASH, js_api=bridge, confirm_close=not self_test,
                                   background_color="#F3F1EC", text_select=True, **window_size(_room()))
    bridge._window = window
    state = {"desk": None, "code": 0, "checks": []}

    stopping = threading.Lock()

    def stop_engine() -> None:
        # Called when the window closes and again when the window library returns: the second
        # call waits for the first, so the app ends only after the engine has locked the vault.
        with stopping:
            desk, state["desk"] = state["desk"], None
            if desk is not None:
                desk.stop()                              # the engine stops serving and locks the vault

    window.events.closed += stop_engine
    window.events.loaded += lambda: _run(window, BRIDGE_SCRIPT)   # every page: see BRIDGE_SCRIPT

    def work() -> None:
        if getattr(webview, "renderer", None) == "mshtml":
            # No WebView2: pywebview took the old Internet Explorer without a word, where the screen stays empty.
            state["no_view"], window.confirm_close = True, False
            window.destroy()
            return
        try:
            desk = prepare(rules_only=rules_only, status=lambda message: _set_status(window, message + "..."))
            desk.start(out=open(os.devnull, "w", encoding="utf-8"), ui=False, open_browser=False)
            state["desk"] = desk
            window.load_url(desk.url())
            desk.wait_ready()
            if self_test:
                _self_test(window, bridge, state, report, flow, invitation)
                window.destroy()
            elif close_after is not None:
                threading.Timer(close_after, window.destroy).start()
        except StartError as exc:
            state["code"] = exc.code
            if state["desk"] is None:
                _set_status(window, exc.message, stopped=True)
            else:
                window.load_html(_stop_page(exc.message))
            if self_test:
                print(f"FAIL start: {exc.message}", file=report or sys.stderr)
                window.destroy()
        except Exception as exc:                         # noqa: BLE001 - shown plainly, never with content
            state["code"] = 1
            _set_status(window, "ClinicSafeAI can't start because of an unexpected problem. Open it again, "
                                "or ask your IT support.", stopped=True)
            if self_test:
                print(f"FAIL start: unexpected {type(exc).__name__}", file=report or sys.stderr)
                window.destroy()

    localization = {"global.quitConfirmation": "Quit ClinicSafeAI? Files that are open are closed, and your "
                                               "records are locked."}
    try:
        webview.start(work, gui=GUI.get(sys.platform), private_mode=True, localization=localization, debug=False)
    except Exception as exc:                             # e.g. WebView2 missing: the browser fallback is used
        raise RuntimeError(type(exc).__name__) from None
    finally:
        stop_engine()
    if state.get("no_view"):
        raise RuntimeError("no WebView2")
    if self_test and state["code"] == 0 and not all(ok for _, ok in state["checks"]):
        return 1
    return state["code"]


def _self_test(window, bridge: Bridge, state: dict, report, flow: bool = False, invitation: str | None = None) -> None:
    """Build workflow: the window shows the real screen (set-up or unlock page) from the engine, and
    the page can reach the save bridge and hear its answer, under the screen's real security policy.
    With `flow` (the build workflow only: it sets up records), a synthetic note is then taken through
    the screen in the window, from set-up to a saved download (app/launcher/window_check.py); with an `invitation`, at the
    clinic's server it was made for."""
    out = report or sys.stderr
    heading = ""
    for _ in range(120):
        heading = _page_text(window, "(document.querySelector('h1') || {}).textContent || ''")
        if heading and heading != "ClinicSafeAI":
            break
        time.sleep(0.5)
    checks = [("native window shows the review screen", heading in ("Set up ClinicSafeAI", "ClinicSafeAI is locked")),
              ("save bridge refuses a name that is not neutral",
               bridge.save_file("smith_john.pdf", base64.b64encode(b"x").decode()).get("error") == "refused"),
              ("the page reaches the save bridge and gets its answer", _round_trip(window)),
              ("the page can copy text", _page_text(window, CAN_COPY) in ("clipboard", "command"))]
    if flow and heading == "Set up ClinicSafeAI" and all(ok for _, ok in checks):
        from app.launcher import window_check

        checks += window_check.run_clinic(window, bridge, _page_text, invitation) if invitation else window_check.run_flow(window, bridge, _page_text)
    state["checks"] = checks
    for name, ok in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f" ({html.escape(heading)[:60]})"), file=out)


def _round_trip(window) -> bool:
    """The page calls the bridge the way a download does and waits for the answer event. The name
    is one the bridge refuses, so no dialog opens and nothing is written."""
    ticket = "probe-" + secrets.token_hex(8)
    deadline = time.monotonic() + ROUND_TRIP_SECONDS
    ready = ("(typeof window.pywebview === 'object' && window.pywebview.api && "
             "typeof window.pywebview.api.save_file === 'function') ? 'ready' : ''")
    while _page_text(window, ready) != "ready":
        if time.monotonic() > deadline:
            return False
        time.sleep(0.25)
    _run(window, "window.__csaProbe = '';"
                 f"window.addEventListener('{SAVED_EVENT}', function (e) {{ window.__csaProbe = JSON.stringify(e.detail); }});"
                 f"window.pywebview.api.save_file('smith_john.pdf', 'eA==', '{ticket}'); 'started'")
    while time.monotonic() <= deadline:
        text = _page_text(window, "window.__csaProbe || ''")
        if text:
            try:
                detail = json.loads(text)
            except ValueError:
                return False
            return detail == {"saved": False, "error": "refused", "ticket": ticket}
        time.sleep(0.25)
    return False
