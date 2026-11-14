"""Starting the engine from a terminal: vault setup and unlock, and the browser address (R1.2, R7.3, R7.5).

Until contract v0.2.0 adds the vault routes and the desktop shell exists, the vault is handled in
the terminal:

    python -m app.engine setup      # once: choose a PIN and a retention period; shows the recovery passphrase
    python -m app.engine --ui       # asks for the PIN, then serves the review screen on this computer

The PIN and the recovery passphrase are read with getpass and never written anywhere. The browser
address carries the per-launch token after "#", so the browser never sends it to the server and it
never appears in a request line.
"""

from __future__ import annotations

import getpass
import json
import os
import sys
import webbrowser
from pathlib import Path
from typing import Callable

from contracts import CONTRACT_VERSION
from deid.vault import create_vault, open_vault, purge_if_due
from deid.vault.keys import MIN_PIN_LENGTH, KeyStore, PinLocked, VaultKeys, VaultLocked

HOST = "127.0.0.1"
UNLOCK_TRIES = 3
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


def setup(path, key_store: KeyStore, ask: Ask = terminal_ask, out=None) -> None:
    """First run: PIN, retention period, encrypted vault, recovery passphrase shown once (R7.5)."""
    out = out if out is not None else sys.stdout
    path = Path(path)
    if path.exists():
        _stop("A vault already exists on this computer. Nothing was changed.")
    pin = ask(f"Choose a PIN ({MIN_PIN_LENGTH} or more characters): ", True)
    if len(pin) < MIN_PIN_LENGTH:
        _stop(f"The PIN needs at least {MIN_PIN_LENGTH} characters. Nothing was set up.")
    if ask("Enter the PIN again: ", True) != pin:
        _stop("The two PINs do not match. Nothing was set up.")
    answer = ask("Keep originals and codes for how many days? ", False).strip()
    try:
        retention = int(answer)
    except ValueError:
        retention = 0
    if retention < 1:
        _stop("Please enter a whole number of days, 1 or more. Nothing was set up.")
    path.parent.mkdir(parents=True, exist_ok=True)
    vault, passphrase = create_vault(path, key_store, pin, retention)
    vault.close()
    print("\nThe encrypted vault is set up on this computer.", file=out)
    print("Recovery passphrase (shown only now; store it somewhere safe, away from this computer):", file=out)
    print(f"    {passphrase}", file=out)
    print("Without it, a forgotten PIN or a new computer means the stored names cannot be restored.\n", file=out)


def unlock(path, key_store: KeyStore, ask: Ask = terminal_ask, out=None):
    """Open the vault with the PIN (R7.3): up to three tries. Returns the open vault and the PIN
    check used by Restore names. A wrong or locked PIN at restore time is a refusal, never an error."""
    out = out if out is not None else sys.stderr
    vault = None
    for _ in range(UNLOCK_TRIES):
        try:
            vault = open_vault(path, key_store, ask("Vault PIN: ", True))
        except PinLocked:
            _stop("Too many wrong PINs. Please wait five minutes, then start again.")
        except VaultLocked:
            _stop("This computer has no key for the vault. Please contact your administrator, who holds the "
                  "recovery passphrase.")
        if vault is not None:
            break
        print("That PIN was not accepted.", file=out)
    if vault is None:
        _stop("The vault stays locked. Please start again.")
    purge_if_due(vault)
    keys = VaultKeys(key_store)

    def pin_check(pin: str) -> bool:
        try:
            return keys.check_pin(pin)
        except (PinLocked, VaultLocked):
            return False

    return vault, pin_check


def browser_url(port: int, token: str) -> str:
    return f"http://{HOST}:{port}/#token={token}"


def announce(port: int, token: str, out=None, err=None, ui: bool = False, open_browser: bool = False) -> None:
    """One JSON handshake line on stdout for the desktop shell (spec 4.2); for the browser, the
    address goes to stderr so stdout stays one line."""
    out = out if out is not None else sys.stdout
    err = err if err is not None else sys.stderr
    hello = {"clinicsafeai_engine": {"host": HOST, "port": port, "token": token,
                                     "contract_version": CONTRACT_VERSION}}
    print(json.dumps(hello), file=out, flush=True)
    if ui:
        url = browser_url(port, token)
        print(f"\nClinicSafeAI is running on this computer only. Open:\n    {url}\nPress Ctrl+C to stop; "
              "open files are discarded when it stops.\n", file=err, flush=True)
        if open_browser:
            webbrowser.open(url)
