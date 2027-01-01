"""The app window, checked from the inside (build workflow: --self-test-window with CI=true; D-40).

Drives the real screen in the real web view the way a physician would: set up the records, paste a
synthetic note, approve it and press Download. The "Save as" dialog is answered by the check with
a file in a temporary folder; everything else is the product path (page -> window bridge -> file).
The browser tests cannot see this path: a download can work in a browser tab and be dropped in the
window. Synthetic text only; each step reports its outcome and nothing else.

It sets up records, so it runs only where the caller says so (the build workflow, an empty home
folder, the development key store) and only when the screen offers set-up, never on existing records.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import time
from pathlib import Path

NOTE = "Patient: Rosa Delgado  MRN: 7731904\nSeen for gout.\n"       # synthetic
MUST_NOT_APPEAR = ("Delgado", "7731904")
PIN, PASSWORD = "246813", "check of this window"                     # this check's temporary records only
STEP_SECONDS = 60.0

# Small helpers in the page, run as plain script (the screen's policy forbids eval, not this).
HELPERS = r"""(function () {
  var csa = {
    find: function (selector, text) {
      return Array.prototype.find.call(document.querySelectorAll(selector), function (e) {
        return (e.textContent || '').replace(/\s+/g, ' ').trim().indexOf(text) === 0;
      }) || null;
    },
    field: function (text) {
      var label = csa.find('label', text);
      if (label) { return label.control || label.querySelector('input, textarea, select'); }
      return Array.prototype.find.call(document.querySelectorAll('input, textarea, select'), function (e) {
        return (e.getAttribute('aria-label') || '').indexOf(text) === 0;
      }) || null;
    },
    type: function (text, value) {
      var el = csa.field(text);
      if (!el) { return ''; }
      var proto = el.tagName === 'TEXTAREA' ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(el, value);
      el.dispatchEvent(new Event('input', { bubbles: true }));
      return 'ok';
    },
    press: function (selector, text) {
      var el = csa.find(selector, text);
      if (!el || el.disabled) { return ''; }
      el.click();
      return 'ok';
    },
    tick: function (text) {
      var el = csa.field(text);
      if (!el) { return ''; }
      if (!el.checked) { el.click(); }
      return 'ok';
    },
    has: function (selector, text) { return csa.find(selector, text) ? 'ok' : ''; },
    badge: function () {
      var e = document.querySelector('.review .badge');
      return e ? (e.textContent || '').trim() : '';
    },
    items: function () { return String(document.querySelectorAll('.checklist button.item').length); }
  };
  window.__csa = csa;
  return 'ok';
})()"""


def _js(call: str, *args: str) -> str:
    return f"window.__csa ? window.__csa.{call}({', '.join(json.dumps(a) for a in args)}) : ''"


def run_flow(window, bridge, page_text, step_seconds: float = STEP_SECONDS) -> list[tuple[str, bool]]:
    """(step, passed) for each step, stopping at the first that fails. `page_text(window, script)`
    runs a script in the page and returns its text."""

    def until(script: str, want=lambda text: text == "ok") -> bool:
        deadline = time.monotonic() + step_seconds
        while True:
            if want(page_text(window, script)):
                return True
            if time.monotonic() > deadline:
                return False
            time.sleep(0.2)

    def clear_review_items() -> bool:
        """With the models, the check may hold an item for the reviewer: keep each one hidden."""
        deadline = time.monotonic() + step_seconds
        while time.monotonic() <= deadline:
            badge = page_text(window, _js("badge"))
            if badge == "Ready to share":
                return True
            if badge == "Needs your check" and page_text(window, _js("items")) not in ("", "0"):
                page_text(window, "window.__csa.press('.checklist button.item', '')")
                until(_js("press", "button", "Keep it hidden"))
            time.sleep(0.3)
        return False

    folder = Path(tempfile.mkdtemp(prefix="csa-window-"))
    asked: list[str] = []
    real_ask = bridge._ask

    def save_here(name: str) -> str:
        asked.append(name)
        return str(folder / name)

    def files() -> list[Path]:
        return sorted(p for p in folder.iterdir() if p.is_file())

    def download_is_clean() -> bool:
        saved = files()
        if len(saved) != 1 or asked != [saved[0].name] or not saved[0].name.startswith("deidentified_"):
            return False
        text = saved[0].read_text(encoding="utf-8", errors="replace")
        return "[PATIENT-" in text and "[MRN-" in text and not any(value in text for value in MUST_NOT_APPEAR)

    def cancelled() -> bool:
        bridge._ask = lambda name: None                  # the physician closes the dialog
        before = len(files())
        return (until(_js("press", "button", "Download for AI"))
                and until(_js("has", ".banner", "Not saved")) and len(files()) == before)

    steps = [
        ("window: set up the records on the screen",
         lambda: page_text(window, HELPERS) == "ok"
         and until(_js("type", "Choose a password", PASSWORD)) and until(_js("type", "Enter the password again", PASSWORD))
         and until(_js("press", "button", "Continue"))
         and until(_js("type", "Choose a PIN", PIN))
         and until(_js("press", "button", "Set up"))
         and until(_js("tick", "I have stored the recovery passphrase"))
         and until(_js("press", "button", "Continue"))),
        ("window: paste a synthetic note and check it",
         lambda: until(_js("type", "Paste the clinical text", NOTE))
         and until(_js("press", "button", "Check this text"))
         and clear_review_items()),
        ("window: approve",
         lambda: until(_js("tick", "I know of no remaining information"))
         and until(_js("press", "button", "Approve"))
         and until(_js("badge"), lambda text: text == "Approved")
         and until(_js("press", "button", "I understand"))),
        ("window: Download asks where to save and the screen says it was saved",
         lambda: until(_js("press", "button", "Download for AI"))
         and until(_js("has", ".banner", "Saved as deidentified_"))),
        ("window: the saved file has codes in place of the identifiers", download_is_clean),
        ("window: closing the save dialog is reported as not saved", cancelled),
    ]
    results: list[tuple[str, bool]] = []
    bridge._ask = save_here
    try:
        for name, step in steps:
            try:
                passed = bool(step())
            except Exception:                            # noqa: BLE001 - the outcome is the report
                passed = False
            results.append((name, passed))
            if not passed:
                break
    finally:
        bridge._ask = real_ask
        shutil.rmtree(folder, ignore_errors=True)        # synthetic, and removed all the same
    return results
