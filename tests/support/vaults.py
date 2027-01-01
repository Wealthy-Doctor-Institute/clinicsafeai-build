"""Vaults for tests that are not about the way in (F-08): one password for all of them, given in this one place."""

import json
from pathlib import Path

from argon2 import PasswordHasher, Type

from contracts import VaultError
from deid.vault import access
from deid.vault.keys import new_recovery_passphrase, wrap_key
from deid.vault.store import SqlCipherVault, write_recovery

PASSWORD, NEW_PASSWORD = "blue kettle seven", "green lamp twelve"


class DesktopVault(access.DesktopVault):
    """The app's vault. A call without a password means PASSWORD; a PIN given to an app that was opened again comes after the
    sign-in, as the person does it. With a password in the call, nothing is changed."""

    def setup(self, *given) -> str:
        return super().setup(*(given if len(given) == 3 else (PASSWORD, *given)))

    def recover(self, passphrase, *given) -> None:
        super().recover(passphrase, *(given if len(given) == 2 else (PASSWORD, *given)))

    def unlock(self, pin) -> None:
        signed_in = self._held is not None
        try:
            super().unlock(pin)
        except VaultError as refused:
            if signed_in or refused.code != "password_needed":
                raise
            self.sign_in(PASSWORD)
            self.lock()
            super().unlock(pin)


def vault_of_1_7_1(path, key_store, pin: str, days: int = 365, people=()) -> tuple[bytes, str, list[str]]:
    """
    A vault as 1.7.1 left it when the app was closed: the key and the PIN's hash as they are in the key store, nothing of a PIN
    in the file.

    Args:
        path (Path): Where.
        key_store: Any key store.
        pin (str): Its PIN; an easy one too, as it was allowed then.
        days (int): How long names are kept.
        people (Iterable[str]): Patients it holds.

    Returns:
        tuple[bytes, str, list[str]]: The key, the recovery passphrase and the patients' codes.
    """
    key, passphrase = bytes(range(32)), new_recovery_passphrase()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with SqlCipherVault.create(path, key, days) as db:
        codes = [db.token_for("PATIENT", name, f"doc-{n}") for n, name in enumerate(people)]
        db.purge()
    write_recovery(Path(path), json.loads(json.dumps(wrap_key(key, passphrase))))
    key_store.set("vault-key", key.hex())
    key_store.set("pin-hash", PasswordHasher(type=Type.ID).hash(pin))
    return key, passphrase, codes
