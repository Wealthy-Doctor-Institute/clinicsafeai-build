"""Starting the engine from a terminal: optional vault setup, and the browser address (R1.2, R7.5).

The vault starts locked; the review screen sets it up and unlocks it through the /v1/vault routes
(contract 0.2.0). For a computer without the screen, the vault can also be set up once from the
terminal:

    python -m app.engine setup      # choose a PIN and a retention period; shows the recovery passphrase
    python -m app.engine --ui       # serves the review screen on this computer; the PIN is entered there

The PIN is read with getpass and never written anywhere. The browser address carries the
per-launch token after "#", so the browser never sends it to the server and it never appears in
a request line.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Callable

from contracts import CONTRACT_VERSION, VaultError, VaultState

HOST = "127.0.0.1"
Ask = Callable[[str, bool], str]          # (prompt, secret) -> answer


def vault_path() -> Path:
    """Per-user vault location; CLINICSAFEAI_HOME overrides it (tests, a second profile)."""
    home = os.environ.get("CLINICSAFEAI_HOME")
    if home:
        return Path(home) / "vault.db"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "ClinicSafeAI"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "ClinicSafeAI"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "clinicsafeai"
    return base / "vault.db"


def terminal_ask(prompt: str, secret: bool) -> str:
    return getpass.getpass(prompt) if secret else input(prompt)


def _stop(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(2)


_SETUP_ERRORS = {
    "vault_exists": "A vault already exists on this computer. Nothing was changed.",
    "invalid_password": "The password needs 10 to 128 characters, not one character again and again and not a plain run such as "
                        "1234567890. Nothing was set up.",
    "invalid_pin": "The PIN needs 6 to 64 characters, not one character again and again and not a plain run such as 123456. "
                   "Nothing was set up.",
    "invalid_retention": "Please enter a whole number of days, 1 or more. Nothing was set up.",
    "key_store_unavailable": "This computer's key store did not answer. Nothing was set up. Please try again.",
}


def setup(access, ask: Ask = terminal_ask, out=None) -> None:
    """First run from the terminal: password, PIN, retention period, recovery passphrase shown once (R7.5).
    `access` is the contract VaultAccess (deid.vault.access.DesktopVault in the app)."""
    out = out if out is not None else sys.stdout
    if access.state() is not VaultState.NOT_SET_UP:
        _stop(_SETUP_ERRORS["vault_exists"])
    from deid.vault.access import PASSWORD_MIN, PIN_MIN   # here, not at the top: the app window's process never loads deid (D-40)

    password = ask(f"Choose a password ({PASSWORD_MIN} or more characters): ", True)
    if ask("Enter the password again: ", True) != password:
        _stop("The two passwords do not match. Nothing was set up.")
    pin = ask(f"Choose a PIN ({PIN_MIN} or more characters): ", True)
    if ask("Enter the PIN again: ", True) != pin:
        _stop("The two PINs do not match. Nothing was set up.")
    answer = ask("Keep originals and codes for how many days? ", False).strip()
    try:
        retention = int(answer)
    except ValueError:
        retention = 0
    try:
        passphrase = access.setup(password, pin, retention)
    except VaultError as exc:
        _stop(_SETUP_ERRORS.get(exc.code, "The vault could not be set up."))
    access.close()
    print("\nThe encrypted vault is set up on this computer.", file=out)
    print("Recovery passphrase (shown only now; store it somewhere safe, away from this computer):", file=out)
    print(f"    {passphrase}", file=out)
    print("Without it, a forgotten password or a new computer means the stored names cannot be restored.\n", file=out)


def browser_url(port: int, token: str) -> str:
    return f"http://{HOST}:{port}/#token={token}"


def announce(port: int, token: str, out=None, err=None, ui: bool = False, open_browser: bool = False) -> None:
    """One JSON handshake line on stdout for the desktop shell (spec 4.2). That private handshake
    is the only output that carries the launch token. For the browser, a status line goes to
    stderr without the token (SEC-5): the browser is opened with the token in the URL fragment.
    Only when no browser could be opened and stderr is an interactive terminal is the full
    address shown, so a collected log or support capture never holds a usable credential."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    hello = {"clinicsafeai_engine": {"host": HOST, "port": port, "token": token,
                                     "contract_version": CONTRACT_VERSION}}
    print(json.dumps(hello), file=out, flush=True)
    if not ui:
        return
    url = browser_url(port, token)
    opened = False
    if open_browser:
        try:
            opened = bool(webbrowser.open(url))
        except Exception:                       # no browser on this system: fall through to the message
            opened = False
    plain = f"http://{HOST}:{port}/"
    if opened:
        print(f"\nClinicSafeAI is running on this computer only ({plain}). The review screen opened in your "
              "browser.\nPress Ctrl+C to stop; open files are discarded when it stops.\n", file=err, flush=True)
    elif _is_terminal(err):
        print(f"\nClinicSafeAI is running on this computer only. Open:\n    {url}\nThis address contains a "
              "one-time key for this launch: do not share it or paste it anywhere.\nPress Ctrl+C to stop; "
              "open files are discarded when it stops.\n", file=err, flush=True)
    else:
        print(f"\nClinicSafeAI is running on this computer only ({plain}). The browser could not be opened and "
              "the address with its key is shown only in an interactive terminal.\n", file=err, flush=True)


def _is_terminal(stream) -> bool:
    try:
        return bool(stream.isatty())
    except Exception:
        return False
