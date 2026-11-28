"""The desktop window (D-35): ClinicSafeAI in a window of its own, not a browser tab.

pywebview shows the review screen in the system's own web view: WebView2 (Microsoft Edge) on
Windows, WKWebView on macOS. The window opens at once with a start-up page, the engine starts in
the background (disk check, key store, models), then the window loads the screen from
http://127.0.0.1:<port> with the per-launch token. Closing the window stops the engine and locks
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
import html
import json
import os
import re
import sys
import threading
from pathlib import Path

from app.engine.desktop import StartError
from app.launcher.core import APP_NAME, prepare

# The only names the engine gives a download, a report, an audit report or a restored file (invariant 9).
NEUTRAL_NAME = re.compile(r"(?:deidentified|report|audit|restored)_\d{4}-\d{2}-\d{2}_\d{4}"
                          r"\.(?:txt|md|csv|docx|pdf|xlsx|json|png|jpg|tiff)")
MAX_SAVE_BYTES = 256 * 1024 * 1024
GUI = {"win32": "edgechromium", "darwin": "cocoa"}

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


def available() -> bool:
    try:
        import webview  # noqa: F401
    except Exception:                                    # not installed, or no GUI library on this system
        return False
    return True


class Bridge:
    """Called from the page as window.pywebview.api.<method>. Holds no patient data."""

    def __init__(self) -> None:
        self.window = None
        self.saved: list[str] = []                       # for the self-test: names only

    def save_file(self, name: str, data: str) -> dict:
        """Ask where to save an approved download (or a report) and write it there."""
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
            Path(target).write_bytes(payload)
        except OSError:
            return {"saved": False, "error": "write_failed"}
        self.saved.append(name)
        return {"saved": True}

    def _ask(self, name: str) -> str | None:
        import webview

        save = getattr(getattr(webview, "FileDialog", None), "SAVE", None)
        if save is None:
            save = webview.SAVE_DIALOG
        answer = self.window.create_file_dialog(save, directory=str(Path.home() / "Documents"), save_filename=name)
        if isinstance(answer, (list, tuple)):
            answer = answer[0] if answer else None
        return str(answer) if answer else None


def _set_status(window, text: str, stopped: bool = False) -> None:
    script = (f"document.getElementById('status').textContent = {json.dumps(text)};"
              + ("document.getElementById('card').className = 'card stop';" if stopped else ""))
    try:
        window.evaluate_js(script)
    except Exception:                                    # the window is closing
        pass


def run_native(rules_only: bool = False, close_after: float | None = None, self_test: bool = False,
               report=None) -> int:
    """Open the window, start the engine, show the screen. Returns the exit code; raises
    RuntimeError if the web view cannot start, so the caller can fall back to the browser."""
    import webview

    bridge = Bridge()
    window = webview.create_window(APP_NAME, html=SPLASH, js_api=bridge, width=1440, height=920,
                                   min_size=(1080, 700), confirm_close=not self_test, background_color="#F3F1EC",
                                   text_select=True)
    bridge.window = window
    state = {"desk": None, "code": 0, "checks": []}

    def stop_engine() -> None:
        desk, state["desk"] = state["desk"], None
        if desk is not None:
            desk.stop()                                  # stops serving and locks the vault

    window.events.closed += stop_engine

    def work() -> None:
        try:
            desk = prepare(rules_only=rules_only, status=lambda message: _set_status(window, message + "..."))
            desk.start(out=open(os.devnull, "w", encoding="utf-8"), ui=False, open_browser=False)
            state["desk"] = desk
            window.load_url(desk.url())
            if self_test:
                _self_test(window, bridge, state, report)
                window.destroy()
            elif close_after is not None:
                threading.Timer(close_after, window.destroy).start()
        except StartError as exc:
            state["code"] = exc.code
            _set_status(window, exc.message, stopped=True)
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
    if self_test and state["code"] == 0 and not all(ok for _, ok in state["checks"]):
        return 1
    return state["code"]


def _self_test(window, bridge: Bridge, state: dict, report) -> None:
    """Build workflow: the window shows the real screen (set-up or unlock page) from the engine."""
    import time

    out = report or sys.stderr
    heading = ""
    for _ in range(120):
        try:
            heading = window.evaluate_js("(document.querySelector('h1') || {}).textContent || ''") or ""
        except Exception:
            heading = ""
        if heading and heading != "ClinicSafeAI":
            break
        time.sleep(0.5)
    checks = [("native window shows the review screen", heading in ("Set up ClinicSafeAI", "ClinicSafeAI is locked")),
              ("save bridge refuses a name that is not neutral",
               bridge.save_file("smith_john.pdf", base64.b64encode(b"x").decode()).get("error") == "refused")]
    state["checks"] = checks
    for name, ok in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}" + ("" if ok else f" ({html.escape(heading)[:60]})"), file=out)
