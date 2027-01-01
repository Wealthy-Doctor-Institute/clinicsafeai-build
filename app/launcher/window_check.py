"""The app window, checked from the inside (build workflow: --self-test-window with CI=true; D-40).

Drives the real screen in the real web view the way a physician would: set up the records, paste a
synthetic note, approve it and press Download. The "Save as" dialog is answered by the check with
a file in a temporary folder; everything else is the product path (page -> window bridge -> file).
The browser tests cannot see this path: a download can work in a browser tab and be dropped in the
window. Synthetic text only; each step reports its outcome and nothing else.

It sets up records, so it runs only where the caller says so (the build workflow, an empty home
folder, the development key store) and only when the screen offers set-up, never on existing records.

`run_clinic` takes the same window to a clinic's server with an invitation, as a new person does, and presses every
button there that gives a file (D-76: the server's tests stopped at its answer, the browser tests saved through a browser).
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import tempfile
import time
from pathlib import Path

NOTE = "Patient: Rosa Delgado  MRN: 7731904\nSeen for gout.\n"       # synthetic
MUST_NOT_APPEAR = ("Delgado", "7731904")
PIN, PASSWORD = "246813", "check of this window"                     # this check's temporary records only
LETTER = NOTE.replace("\n", "\r\n").encode("utf-8-sig")               # given as a file: has to come back to the byte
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
    text: function (selector) { return (document.querySelector(selector) || {}).textContent || ''; },
    give: function (name, base64) {
      var el = document.querySelector('input[type=file]');
      if (!el) { return ''; }
      var given = new DataTransfer();
      given.items.add(new File([Uint8Array.from(atob(base64), function (c) { return c.charCodeAt(0); })], name));
      el.files = given.files;
      el.dispatchEvent(new Event('change', { bubbles: true }));
      return 'ok';
    },
    stays: function () {     // neither a file dropped beside a form nor the side button of a mouse leaves the screen
      return [new DragEvent('drop', { bubbles: true, cancelable: true }), new MouseEvent('mouseup', { bubbles: true, cancelable: true, button: 3 })]
        .some(function (e) { return document.body.dispatchEvent(e); }) ? '' : 'ok';
    },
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


class _Hand:
    """Works the screen in the window, and answers the "Save as" dialog with a folder of its own."""

    def __init__(self, window, bridge, page_text, step_seconds: float) -> None:
        """
        Args:
            window: pywebview's window.
            bridge (Bridge): What the page saves through (native.py); only its dialog is replaced.
            page_text (Callable): Runs a script in the page and returns its text.
            step_seconds (float): How long one press or one sight may take to come.
        """
        self._window, self._bridge, self._page_text, self._seconds = window, bridge, page_text, step_seconds
        self.folder, self.asked = Path(tempfile.mkdtemp(prefix="csa-window-")), []

    def read(self, call: str, *args: str) -> str:
        return self._page_text(self._window, _js(call, *args))

    def until(self, call: str, *args: str, want=lambda text: text == "ok") -> bool:
        deadline = time.monotonic() + self._seconds
        while not want(self.read(call, *args)):
            if time.monotonic() > deadline:
                return False
            time.sleep(0.2)
        return True

    def begin(self) -> bool:
        return self._page_text(self._window, HELPERS) == "ok"

    def press(self, *names: str, among: str = "button") -> bool:
        return all(self.until("press", among, name) for name in names)

    def fill(self, **values: str) -> bool:
        """Each field by the first words of its label, with _ for a space."""
        return all(self.until("type", label.replace("_", " "), value) for label, value in values.items())

    def shows(self, selector: str, text: str) -> bool:
        return self.until("has", selector, text)

    def clear_review_items(self) -> bool:
        """With the models, the check may hold an item for the reviewer: keep each one hidden."""
        deadline = time.monotonic() + self._seconds
        while time.monotonic() <= deadline:
            badge = self.read("badge")
            if badge == "Ready to share":
                return True
            if badge == "Needs your check" and self.read("items") not in ("", "0"):
                self.read("press", ".checklist button.item", "")
                self.press("Keep it hidden")
            time.sleep(0.3)
        return False

    def approve(self) -> bool:
        return (self.until("tick", "I know of no remaining information") and self.press("Approve")
                and self.until("badge", want=lambda text: text == "Approved") and self.press("I understand"))

    def files(self) -> list[Path]:
        return sorted(p for p in self.folder.iterdir() if p.is_file())

    def saves(self, button: str, name: str, said: str = "Saved as ") -> bytes | None:
        """What is on the disk once `button` was pressed and the screen said that it saved it, under a name that begins so."""
        before = len(self.asked)
        if not (self.press(button) and self.shows(".banner", said + name) and len(self.asked) == before + 1):
            return None
        path = self.folder / self.asked[-1]
        return path.read_bytes() if path.name.startswith(name) and path.is_file() else None

    def arrives(self, name: str) -> bool:
        """For a button after which the screen says nothing."""
        deadline = time.monotonic() + self._seconds
        while not (found := any(p.name.startswith(name) and p.stat().st_size for p in self.files())) and time.monotonic() <= deadline:
            time.sleep(0.2)
        return found

    def walk(self, steps) -> list[tuple[str, bool]]:
        """(step, passed) for each step, stopping at the first that fails."""
        results: list[tuple[str, bool]] = []
        real_ask, self._bridge._ask = self._bridge._ask, self._save_here
        try:
            for name, step in steps:
                try:
                    passed = bool(step())
                except Exception:                        # noqa: BLE001 - the outcome is the report
                    passed = False
                results.append((f"window: {name}", passed))
                if not passed:
                    break
        finally:
            self._bridge._ask = real_ask
            shutil.rmtree(self.folder, ignore_errors=True)   # synthetic, and removed all the same
        return results

    def _save_here(self, name: str) -> str:
        self.asked.append(name)
        return str(self.folder / name)

    def cancelled(self, button: str, among: str = "button") -> bool:
        before, self._bridge._ask = len(self.files()), lambda name: None       # the physician closes the dialog
        try:
            return self.press(button, among=among) and self.shows(".banner", "Not saved") and len(self.files()) == before
        finally:
            self._bridge._ask = self._save_here


def _is_clean(saved: bytes) -> bool:
    text = saved.decode("utf-8", errors="replace")
    return "[PATIENT-" in text and "[MRN-" in text and not any(value in text for value in MUST_NOT_APPEAR)


def run_flow(window, bridge, page_text, step_seconds: float = STEP_SECONDS) -> list[tuple[str, bool]]:
    """One computer alone: (step, passed) for each step, stopping at the first that fails. `page_text(window, script)`
    runs a script in the page and returns its text."""
    hand = _Hand(window, bridge, page_text, step_seconds)

    def download_is_clean() -> bool:
        saved = hand.files()
        return (len(saved) == 1 and hand.asked == [saved[0].name] and saved[0].name.startswith("deidentified_")
                and _is_clean(saved[0].read_bytes()))

    return hand.walk([
        ("set up the records on the screen",
         lambda: hand.begin() and hand.until("stays") and hand.fill(Choose_a_password=PASSWORD, Enter_the_password_again=PASSWORD) and hand.press("Continue")
         and hand.fill(Choose_a_PIN=PIN) and hand.press("Set up")
         and hand.until("tick", "I have stored the recovery passphrase") and hand.press("Continue")),
        ("paste a synthetic note and check it",
         lambda: hand.fill(Paste_the_clinical_text=NOTE) and hand.press("Check this text") and hand.clear_review_items()),
        ("approve", hand.approve),
        ("Download asks where to save and the screen says it was saved",
         lambda: hand.press("Download for AI") and hand.shows(".banner", "Saved as deidentified_")),
        ("the saved file has codes in place of the identifiers", download_is_clean),
        ("closing the save dialog is reported as not saved", lambda: hand.cancelled("Download for AI")),
        ("History's audit report is saved", lambda: hand.press("History", "Export audit report") and hand.arrives("audit_")),
    ])


def run_clinic(window, bridge, page_text, invitation: str, step_seconds: float = STEP_SECONDS) -> list[tuple[str, bool]]:
    """
    A new person at a clinic: joins the server, signs in for the first time, shares a file and has every kind of file back.

    Args:
        invitation (str): As the screen of whoever manages the server writes it (app/ui/src/invitation.ts), for somebody who may
            check files and see names.

    Returns:
        list[tuple[str, bool]]: As `run_flow`.
    """
    hand, letter = _Hand(window, bridge, page_text, step_seconds), base64.b64encode(LETTER).decode()
    kept: dict[str, bytes] = {}

    def authenticator() -> bool:
        from app.engine.clinic.accounts import authenticator_code

        hand.press("Can’t scan it?")
        secret = re.sub(r"\s", "", hand.read("text", ".qr .code"))
        return hand.fill(Six_digits=authenticator_code(secret, int(time.time() // 30))) and hand.press("Finish")

    def same_as_before(button: str, name: str, right) -> bool:
        kept[name] = hand.saves(button, name) or b""
        return right(kept[name])

    def names_are_back(saved: bytes) -> bool:
        return all(value.encode() in saved for value in MUST_NOT_APPEAR)

    def coded() -> str:
        return base64.b64encode(kept["deidentified_"]).decode()

    return hand.walk([
        ("join the clinic's server with an invitation",
         lambda: hand.begin() and hand.press("Use the clinic’s server") and hand.until("stays") and hand.fill(Paste_the_invitation=invitation)
         and hand.press("Connect") and hand.shows("h1", "Your first sign-in")),
        ("the first sign-in, with an authenticator app",
         lambda: hand.until("stays") and hand.fill(Choose_a_password=PASSWORD, Enter_the_password_again=PASSWORD)
         and hand.press("Continue") and hand.shows("h1", "Set up your authenticator") and authenticator() and hand.shows("nav button", "Shared files")),
        ("check a file on the server and approve it",
         lambda: hand.press("New file") and hand.until("give", "letter.txt", letter) and hand.clear_review_items() and hand.approve()),
        ("download it for AI", lambda: same_as_before("Download for AI", "deidentified_", _is_clean)),
        ("its report", lambda: hand.press("Report") and (hand.saves("Download report (PDF)", "report_", "Report saved as ") or b"").startswith(b"%PDF")),
        ("Shared files: the original, to the byte",
         lambda: hand.press("Shared files") and same_as_before("Download the original", "original_", LETTER.__eq__)),
        ("Shared files: with the real names", lambda: same_as_before("Download with real names", "restored_", names_are_back)),
        ("Shared files: for AI, once more", lambda: same_as_before("Download for AI", "deidentified_", _is_clean)),
        ("Restore names in a pasted answer",
         lambda: hand.press("Restore names") and hand.fill(AI_answer=kept["deidentified_"].decode("utf-8-sig")) and hand.press("Restore names", among="form button")
         and hand.until("text", "pre.result", want=lambda text: names_are_back(text.encode()))),
        ("Restore names in a file",
         lambda: hand.press("Clear") and hand.until("give", "answer.txt", coded())
         and hand.press("Restore names", among="form button") and hand.shows(".banner", "Saved as restored_")
         and names_are_back((hand.folder / hand.asked[-1]).read_bytes())),
        ("closing the save dialog is reported as not saved",
         lambda: hand.press("Clear") and hand.until("give", "answer.txt", coded()) and hand.cancelled("Restore names", among="form button")),
    ])
