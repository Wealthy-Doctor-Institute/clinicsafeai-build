"""The Mac lock-out of 2026-12-18 on a real Keychain (D-52; R7.3, R7.5).

An earlier version kept the vault key and the PIN in three Keychain entries. This version reads them
once into an entry of its own. On a tester's Mac that reading was refused, one wrong recovery
passphrase followed, and from then on every PIN was answered with "not set up on this computer yet".
This script takes a real login Keychain through the same steps and checks that the PIN opens the
vault once more and a password is chosen (F-08), that two running copies of the app do not undo each other's writes, and that the recovery
passphrase opens a vault whose key is not on the computer at all.

It runs on a macOS build machine (desktop and installer workflows) with /usr/bin/security and the
keyring package, as the app does. Every entry is written under a service name of its own, so the
entries of an installed ClinicSafeAI are never touched, and removed at the end. Synthetic data only;
no key, PIN hash or passphrase is printed. Not covered: the Mac's own password window, which needs a
person to answer it.

    python .github/scripts/mac_keychain_check.py
    python .github/scripts/mac_keychain_check.py --code <earlier checkout> --earlier   # shows the fault
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
from pathlib import Path

SERVICE = "ClinicSafeAI-check"
SLOTS = ("vault-store-1", "vault-store-2")
OLDER = ("vault-key", "pin-hash", "pin-attempts")
PIN, NEW_PIN = "738291", "246813"
PASSWORD, NEW_PASSWORD = "blue kettle seven", "green lamp twelve"
NAME = "Maria Gonzalez"                       # invented
WRONG_PASSPHRASE = "AAAA-" * 7 + "AAAA"
SECONDS = 480                                 # a Keychain call that waits for a window never returns


class Refused:
    """The earlier version's entries while the Mac's window is refused."""

    def get(self, name):
        raise RuntimeError("declined")

    def set(self, name, value):
        raise AssertionError("never written")

    def delete(self, name):
        raise AssertionError("never deleted")


def load(root: Path):
    """deid.vault alone, with its entries under the service name of this check. The detection
    engine and its models are not needed and not loaded."""
    sys.path.insert(0, str(root))
    package = types.ModuleType("deid")
    package.__path__ = [str(root / "deid")]
    sys.modules["deid"] = package
    from contracts import VaultError
    from deid.vault import keys
    from deid.vault.access import DesktopVault

    keys.SERVICE = SERVICE
    return keys, DesktopVault, VaultError


def security(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["/usr/bin/security", *args], capture_output=True, text=True, timeout=60, check=False)


def held() -> list[str]:
    """The names in this version's newest Keychain entry (never the values)."""
    copies = []
    for slot in SLOTS:
        out = security("find-generic-password", "-s", SERVICE, "-a", slot, "-w")
        if out.returncode == 0:
            data = json.loads(out.stdout)
            copies.append((data["generation"], sorted(data["items"])))
    return max(copies)[1] if copies else []


def clean(keys) -> None:
    for slot in SLOTS:
        security("delete-generic-password", "-s", SERVICE, "-a", slot)
    older = keys.KeyringKeyStore()                # removed by the program that wrote them: another would be asked
    for name in OLDER:
        older.delete(name)


def answer(vault_error, call, *args) -> str:
    try:
        call(*args)
    except vault_error as refused:
        return refused.code
    return "ok"


def open_again(root: Path, path: Path, pin: str, token: str) -> str:
    """The app opened again: a new process reads the Keychain and tries the PIN."""
    out = subprocess.run([sys.executable, __file__, "--code", str(root), "--open", str(path), pin, token],
                         capture_output=True, text=True, timeout=SECONDS, check=False)
    return (out.stdout.strip().splitlines() or [f"no answer, exit code {out.returncode}"])[-1]


def opened(root: Path, path: str, secret: str, token: str) -> int:
    """With the password, or with the PIN of an earlier version, after which a password is chosen (F-08)."""
    keys, desktop_vault, vault_error = load(root)
    vault = desktop_vault(Path(path), keys.MacKeychainStore())
    way = getattr(vault, "unlock_with", lambda: "pin")()
    result = answer(vault_error, vault.sign_in if way == "password" else vault.unlock, secret)
    if result == "ok" and hasattr(vault, "choose_password_next") and vault.choose_password_next():
        vault.choose_password(PASSWORD)
    if result == "ok":
        result = "opened" if vault.restore(token)[0] == NAME else "opened, but the name did not come back"
        vault.lock()
    print(result)
    return 0


class Checks:
    def __init__(self) -> None:
        self.failed = 0

    def __call__(self, what: str, passed: bool) -> None:
        print(("ok      " if passed else "FAILED  ") + what, flush=True)
        self.failed += 0 if passed else 1


def run(root: Path, earlier: bool) -> int:
    keys, desktop_vault, vault_error = load(root)
    check = Checks()
    clean(keys)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "vault.db"

        # 1. An earlier version sets the vault up: the key and the PIN go into three Keychain entries.
        older = keys.KeyringKeyStore()
        if earlier:
            vault = desktop_vault(path, older)
            passphrase = vault.setup(PIN, 30)
            token = vault.token_for("PATIENT", NAME, "check")
            vault.lock()
        else:
            from tests.support.vaults import vault_of_1_7_1

            _, passphrase, (token,) = vault_of_1_7_1(path, older, PIN, 30, [NAME])
        check("an earlier version's Keychain entries hold the key and the PIN",
              all(older.get(name) for name in ("vault-key", "pin-hash")) and held() == [])

        # 2. This version, the Mac's window refused: no PIN can open the vault. One wrong passphrase.
        first = desktop_vault(path, keys.MacKeychainStore(legacy=Refused()))
        result = answer(vault_error, first.unlock, PIN)
        check(f"entries refused: the PIN cannot open the saved names ({result})",
              result == ("vault_not_set_up" if earlier else "recovery_needed"))
        new = (NEW_PIN,) if earlier else (NEW_PASSWORD, NEW_PIN)
        result = answer(vault_error, first.recover, WRONG_PASSPHRASE, *new)
        check(f"a wrong recovery passphrase is refused and counted ({result})", result == "recovery_failed")
        check(f"this version's Keychain entry now holds the count and no key {held()}", held() == ["recovery-attempts"])

        # 3. The app is opened again and the entries can be read.
        result = open_again(root, path, PIN, token)
        if earlier:
            check(f"the earlier code is locked out for good, as on the tester's Mac ({result})",
                  result == "vault_not_set_up")
            clean(keys)
            return check.failed
        check(f"opened again: the PIN opens the saved names ({result})", result == "opened")
        check(f"this version's entry holds the way in with a password, and no key {held()}", held() == ["sign-in"])
        left = [name for name in OLDER[:2] if security("find-generic-password", "-s", SERVICE, "-a", name).returncode == 0]
        print("note    the earlier version's entries " + (f"are still here, the Mac did not let them go: {left}" if left else "are gone"))
        result = open_again(root, path, PIN, token)
        check(f"the PIN alone does not open the app any more ({result})", result == "wrong_password")
        result = open_again(root, path, PASSWORD, token)
        check(f"opened again with the password ({result})", result == "opened")

        # 4. Two copies of the app running: neither undoes what the other wrote.
        one, two = keys.MacKeychainStore(), keys.MacKeychainStore()
        one.get("sign-in")
        two.get("sign-in")
        two.set("check-two", "2")
        one.set("check-one", "1")
        check(f"two running copies keep each other's entries {held()}",
              {"sign-in", "check-one", "check-two"} <= set(held()))

        # 5. The key is not on this computer at all (a new Mac, a Keychain that was reset).
        clean(keys)
        gone = desktop_vault(path, keys.MacKeychainStore())
        check("no key on this computer: the lock screen is told to offer the passphrase", gone.recovery_needed() is True)
        result = answer(vault_error, gone.unlock, PIN)
        check(f"the PIN is answered with the way on, not with 'not set up' ({result})", result == "recovery_needed")
        result = answer(vault_error, gone.recover, passphrase, NEW_PASSWORD, NEW_PIN)
        check(f"the recovery passphrase opens the saved names and sets a new password ({result})", result == "ok")
        gone.lock()
        result = answer(vault_error, gone.unlock, NEW_PIN)
        check(f"after a lock the new PIN opens them ({result})", result == "ok")
        gone.close()
        result = open_again(root, path, NEW_PASSWORD, token)
        check(f"opened again: the new password opens them ({result})", result == "opened")

        # 6. A fresh set-up beside the leftovers of a vault whose file is gone.
        path.unlink()
        fresh = desktop_vault(path, keys.MacKeychainStore())
        result = answer(vault_error, fresh.setup, PASSWORD, PIN, 30)
        check(f"set-up starts again once the vault file is deleted ({result})", result == "ok")
        fresh.close()
    clean(keys)
    check("nothing of this check is left in the Keychain", held() == [])
    return check.failed


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--code", default=str(Path(__file__).resolve().parents[2]), help="the checkout to test")
    parser.add_argument("--earlier", action="store_true", help="the checkout is from before D-52: expect the lock-out")
    parser.add_argument("--open", nargs=3, metavar=("VAULT", "PIN", "CODE"), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if sys.platform != "darwin":
        print("This check needs a Mac: it uses the login Keychain.", file=sys.stderr)
        return 2
    watch = threading.Timer(SECONDS, lambda: (print("FAILED  a Keychain call did not return: is a window waiting?",
                                                    flush=True), os._exit(3)))
    watch.daemon = True
    watch.start()
    root = Path(args.code).resolve()
    if args.open:
        return opened(root, *args.open)
    failed = run(root, args.earlier)
    print("Mac Keychain check:", "passed" if not failed else f"{failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
