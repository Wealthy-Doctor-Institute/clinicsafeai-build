"""F-08: nobody opens the saved names of a computer without something that is not on it. Invented people only."""

import json
import os
import re
import shutil

import pytest
from argon2 import PasswordHasher, Type

from contracts import VaultError
from deid.vault.access import DesktopVault
from deid.vault.keys import MemoryKeyStore
from deid.vault.store import SqlCipherVault, VaultKeyError
from tests.support.vaults import NEW_PASSWORD, PASSWORD, vault_of_1_7_1

PIN, OTHER_PIN = "135790", "864209"


def _from_setup(path, store):
    DesktopVault(path, store).setup(PASSWORD, PIN, 365)


def _after_every_change(path, store):
    vault = DesktopVault(path, store)
    passphrase = vault.setup(PASSWORD, OTHER_PIN, 365)
    vault.change_password(PASSWORD, NEW_PASSWORD)
    vault.change_pin(NEW_PASSWORD, PIN)
    vault.recover(passphrase, PASSWORD, PIN)


def _from_1_7_1(path, store):
    vault_of_1_7_1(path, store, PIN)
    vault = DesktopVault(path, store)
    vault.unlock(PIN)
    vault.choose_password(PASSWORD)


@pytest.fixture(params=[_from_setup, _after_every_change, _from_1_7_1])
def left(request, tmp_path):
    """What is on the computer once the app is closed: (the vault file, the key store's entries)."""
    store = MemoryKeyStore()
    request.param(tmp_path / "vault.db", store)
    vault = DesktopVault(tmp_path / "vault.db", store)
    vault.sign_in(PASSWORD)
    vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
    vault.close()
    return tmp_path / "vault.db", store.dump()


def _store(entries: dict) -> MemoryKeyStore:
    store = MemoryKeyStore()
    for name, value in entries.items():
        store.set(name, value)
    return store


def _opens_without_the_password(path, entries: dict) -> bool:
    """Whether the app, given these entries, opens the vault to somebody who knows the PIN and not the password."""
    for pin in (PIN, OTHER_PIN):
        vault = DesktopVault(path, _store(entries))
        for way in (vault.unlock, vault.check_pin, vault.sign_in, vault.choose_password):
            try:
                way(pin)
                way(NEW_PASSWORD)
            except VaultError:
                pass
        try:
            if vault.codes():
                return True
        except VaultError:
            pass
    return False


def test_f08_no_value_in_the_key_store_is_the_key(left):
    path, entries = left
    found = set(entries.values())
    for value in entries.values():
        found |= set(re.findall(r"[0-9a-fA-F]{64}|[A-Za-z0-9+/=]{40,}", value))
        if value.startswith("{"):
            found |= {str(v) for v in json.loads(value).values()}
    tried = 0
    for text in found:
        for key in (text.encode()[:32], *([bytes.fromhex(text)] if re.fullmatch(r"(..){32}", text) and re.fullmatch(r"[0-9a-f]+", text) else [])):
            if len(key) == 32:
                tried += 1
                with pytest.raises(VaultKeyError):
                    SqlCipherVault.open(path, key)
    assert tried >= 2


def test_f08_nothing_of_the_pin_is_outside_the_vault(left):
    path, entries = left
    assert set(entries) == {"sign-in"}
    everything = json.dumps(entries) + "".join(p.read_bytes().decode("latin-1") for p in path.parent.iterdir())
    for secret in (PIN, PASSWORD, "$argon2id$", "Haddad"):
        assert secret not in everything


def test_f08_the_file_and_the_whole_key_store_in_another_place_ask_for_the_password(left, tmp_path):
    path, entries = left
    there = tmp_path / "stolen"
    there.mkdir()
    for file in (path, path.with_name("vault.db.recovery")):
        shutil.copy(file, there)
    assert not _opens_without_the_password(there / "vault.db", entries)
    vault = DesktopVault(there / "vault.db", _store(entries))
    with pytest.raises(VaultError, match="wrong_password"):
        vault.sign_in(PASSWORD + "!")
    vault.sign_in(PASSWORD)                                                  # the control: with it, they do open
    assert vault.codes()


def test_f08_the_password_alone_opens_nothing_on_another_computer(left):
    path, _ = left
    with pytest.raises(VaultError, match="recovery_needed"):
        DesktopVault(path, MemoryKeyStore()).sign_in(PASSWORD)


def test_f08_writing_or_deleting_entries_never_opens_it(left, tmp_path):
    """Somebody who can write the key store: entries taken away, emptied, or put in from a computer of their own."""
    path, entries = left
    theirs = MemoryKeyStore()
    DesktopVault(tmp_path / "theirs" / "vault.db", theirs).setup(NEW_PASSWORD, OTHER_PIN, 365)
    own, mine = json.loads(theirs.get("sign-in")), json.loads(entries["sign-in"])
    pin_hash = PasswordHasher(type=Type.ID, time_cost=1, memory_cost=8, parallelism=1).hash(OTHER_PIN)
    old = {"vault-key": os.urandom(32).hex(), "pin-hash": pin_hash}
    tries = [{}, {**entries, "sign-in": ""}, {**entries, "sign-in": "{}"}, {"sign-in": theirs.get("sign-in")}, old,
             {**entries, **old}, {**entries, "password-attempts": "", "pin-attempts": ""}]
    tries += [{"sign-in": json.dumps({**mine, name: value})} for name, value in own.items()]                    # one part exchanged
    tries += [{"sign-in": json.dumps({k: v for k, v in mine.items() if k != name})} for name in mine]           # one part gone
    tries += [{"vault-key": value, "pin-hash": pin_hash} for value in (mine["device"], mine["device"][::-1])]
    for entries_now in tries:
        assert not _opens_without_the_password(path, entries_now), sorted(entries_now)
