"""F-08: a vault of 1.7.1 or earlier gets its password, and is never lost on the way. Invented people only."""

import shutil

import pytest

from contracts import VaultError, VaultState
from deid.vault.access import DesktopVault
from deid.vault.keys import KeyStoreUnavailable, MacKeychainStore, MemoryKeyStore
from deid.vault.store import SqlCipherVault
from tests.support.vaults import PASSWORD, vault_of_1_7_1
from tests.test_mac_keychain import tool  # noqa: F401 - a stand-in for the Mac's security tool

PIN, WRONG = "123456", "555123"                                              # a PIN that was allowed then goes on working
OLD = {"vault-key", "pin-hash"}


def code(action, *args) -> str:
    with pytest.raises(VaultError) as told:
        action(*args)
    return told.value.code


@pytest.fixture()
def older(tmp_path):
    store = MemoryKeyStore()
    _, passphrase, codes = vault_of_1_7_1(tmp_path / "vault.db", store, PIN, people=["Lucia Haddad", "Omar Reyes"])
    return tmp_path / "vault.db", store, passphrase, codes


def _whole(vault, codes) -> bool:
    return vault.restore(" ".join(codes))[:2] == ("Lucia Haddad Omar Reyes", 2)


def test_f08_the_pin_is_asked_for_once_and_then_a_password_is_chosen(older):
    path, store, passphrase, codes = older
    vault = DesktopVault(path, store)
    assert (vault.state(), vault.unlock_with(), vault.choose_password_next()) == (VaultState.LOCKED, "earlier_pin", False)
    assert code(vault.unlock, WRONG) == "wrong_pin" and code(vault.choose_password, PASSWORD) == "vault_locked"
    vault.unlock(PIN)
    assert vault.choose_password_next() and vault.state() is VaultState.LOCKED and vault.unlock_with() is None
    assert code(vault.codes) == "vault_locked" and not vault.recovery_needed()                 # the app does not go on without it
    assert code(vault.choose_password, "123456") == "invalid_password" and OLD <= set(store.dump())
    vault.choose_password(PASSWORD)
    assert _whole(vault, codes) and not vault.choose_password_next() and set(store.dump()) == {"sign-in"}
    vault.lock()
    vault.unlock(PIN)                                                        # the PIN stays
    vault.close()
    again = DesktopVault(path, store)
    assert again.unlock_with() == "password"
    again.sign_in(PASSWORD)
    again.check_pin(PIN)
    again.recover(passphrase, PASSWORD, "246802")                            # and so does the passphrase
    assert _whole(again, codes)


def test_f08_wrong_pins_wait_as_before(older):
    vault = DesktopVault(older[0], older[1])
    for _ in range(4):
        assert code(vault.unlock, WRONG) == "wrong_pin"
    assert code(vault.unlock, WRONG) == "pin_locked" and 0 < vault.wait_seconds() <= 300
    assert code(vault.unlock, PIN) == "pin_locked" and 0 < DesktopVault(older[0], older[1]).wait_seconds() <= 300


def test_f08_a_screen_left_at_the_choice_asks_for_the_pin_again(older, monkeypatch):
    vault = DesktopVault(older[0], older[1])
    vault.unlock(PIN)
    later = vault._held.until
    monkeypatch.setattr("deid.vault.keys._steady", lambda: later)
    assert code(vault.choose_password, PASSWORD) == "vault_locked" and vault.unlock_with() == "earlier_pin"


def _moments(older, tmp_path, monkeypatch, work) -> list:
    """What is on the computer before and after each change the work makes: [(the vault file, key-store entries)]."""
    path, store, *_ = older
    taken = []

    def look():
        there = tmp_path / f"moment-{len(taken)}"
        there.mkdir()
        for file in path.parent.glob("vault.db*"):
            shutil.copy(file, there)
        taken.append((there / "vault.db", store.dump()))

    def around(real):
        def step(*args, **kw):
            look()
            out = real(*args, **kw)
            look()
            return out
        return step

    vault = DesktopVault(path, store)
    for where, name in ((MemoryKeyStore, "set"), (MemoryKeyStore, "delete"), (SqlCipherVault, "_set_meta")):
        monkeypatch.setattr(where, name, around(getattr(where, name)))
    work(vault)
    vault.close()
    look()
    monkeypatch.undo()
    return taken


@pytest.fixture()
def moments(older, tmp_path, monkeypatch, cheap_hashes):
    def first_password(vault):
        vault.unlock(PIN)
        vault.choose_password(PASSWORD)
    return _moments(older, tmp_path, monkeypatch, first_password)


def test_f08_cut_off_at_any_moment_it_opens_in_the_old_way_or_in_the_new_one(moments, older):
    ways = []
    for path, entries in moments:
        store = MemoryKeyStore()
        for name, value in entries.items():
            store.set(name, value)
        vault = DesktopVault(path, store)
        ways.append(vault.unlock_with())
        if ways[-1] == "earlier_pin":
            vault.unlock(PIN)
            vault.choose_password(PASSWORD)
        else:
            vault.sign_in(PASSWORD)
            vault.check_pin(PIN)
        assert _whole(vault, older[3]) and not OLD & set(store.dump())       # and the old way is gone once it is open
    assert set(ways) == {"earlier_pin", "password"} and ways == sorted(ways, key=["earlier_pin", "password"].index) and len(ways) > 10


def test_f08_the_old_way_goes_only_after_the_new_one_is_there(moments):
    for _, entries in moments:
        assert OLD <= set(entries) or "sign-in" in entries


@pytest.mark.parametrize("kept", [lambda v: "", lambda v: v[:40], lambda v: v.replace("a", "b"), None])
def test_f08_a_key_store_that_keeps_something_else_changes_nothing(older, monkeypatch, kept):
    path, store, _, codes = older
    before, real = store.dump(), MemoryKeyStore.set

    def lossy(self, name, value):
        if kept is None:
            raise KeyStoreUnavailable("no")
        real(self, name, kept(value) if name == "sign-in" else value)

    vault = DesktopVault(path, store)
    vault.unlock(PIN)
    monkeypatch.setattr(MemoryKeyStore, "set", lossy)
    assert code(vault.choose_password, PASSWORD) == "key_store_unavailable" and store.dump() == before
    monkeypatch.undo()
    vault.choose_password(PASSWORD)
    assert _whole(vault, codes)


def test_f08_a_damaged_or_foreign_file_is_told_before_a_password_is_asked_for(older):
    path, store, passphrase, _ = older
    whole = path.read_bytes()
    path.write_bytes(whole[:5000])
    assert code(DesktopVault(path, store).unlock, PIN) == "vault_damaged"
    path.write_bytes(whole)
    store.set("vault-key", "ab" * 32)
    vault = DesktopVault(path, store)
    assert code(vault.unlock, PIN) == "recovery_needed" and not vault.choose_password_next()
    vault.recover(passphrase, PASSWORD, "246802")
    assert set(store.dump()) == {"sign-in"}


def test_f08_recovery_in_a_vault_of_1_7_1_removes_the_old_way_too(older):
    path, store, passphrase, codes = older
    vault = DesktopVault(path, store)
    vault.recover(passphrase, PASSWORD, "246802")
    assert _whole(vault, codes) and set(store.dump()) == {"sign-in"}


def test_f08_names_for_the_clinic_come_from_a_vault_without_a_password_too(older):
    path, store, _, codes = older
    before = store.dump()
    vault = DesktopVault(path, store)
    with vault.opened_once(PIN) as names:
        assert {c["code"] for c in names.codes()} == set(codes)
    assert store.dump() == before and vault.unlock_with() == "earlier_pin"


# -- macOS ------------------------------------------------------------------------------------------------
def test_f08_the_entries_of_1_3_0_on_a_mac_go_and_do_not_come_back(tmp_path, tool):  # noqa: F811
    """They hold the vault key as it is, and were only ever copied."""
    _, command = tool
    first = MemoryKeyStore()
    *_, codes = vault_of_1_7_1(tmp_path / "vault.db", first, PIN, people=["Lucia Haddad", "Omar Reyes"])
    slots = MacKeychainStore(command, legacy=None)
    for name, value in first.dump().items():                                 # as 1.3.0 wrote them: three items
        slots._run(["add-generic-password", "-s", "ClinicSafeAI", "-a", name, "-X", value.encode().hex()])
    asked = []

    class Older(MemoryKeyStore):
        def get(self, name):
            asked.append(name)
            return first.get(name)

    vault = DesktopVault(tmp_path / "vault.db", MacKeychainStore(command, legacy=Older()))
    vault.unlock(PIN)
    vault.choose_password(PASSWORD)
    vault.close()
    assert all(slots._find(name) is None for name in OLD)
    asked.clear()
    again = DesktopVault(tmp_path / "vault.db", MacKeychainStore(command, legacy=Older()))
    assert again.unlock_with() == "password"
    again.sign_in(PASSWORD)
    assert _whole(again, codes) and asked == [] and not OLD & set(again._store._read_slots())


def test_f08_a_mac_that_does_not_allow_it_still_has_its_password(tmp_path, tool, monkeypatch):  # noqa: F811
    _, command = tool
    store = MacKeychainStore(command, legacy=None)
    vault_of_1_7_1(tmp_path / "vault.db", store, PIN)

    def refuse(self, name):
        raise KeyStoreUnavailable("declined")

    vault = DesktopVault(tmp_path / "vault.db", store)
    vault.unlock(PIN)
    monkeypatch.setattr(MacKeychainStore, "forget_older", lambda self: refuse(self, ""))
    vault.choose_password(PASSWORD)
    vault.close()
    vault.sign_in(PASSWORD)
    assert not OLD & set(store._read_slots())
