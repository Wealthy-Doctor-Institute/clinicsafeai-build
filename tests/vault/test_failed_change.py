"""F-08: an answer about a password is true. When it says that a change failed, the password, the PIN and the passphrase from
before open the vault as they did; when it says that it worked, the new ones do and the old ones do not. Tried with a key
store that fails at every single call, one after another. Invented people only."""

import json
import shutil
import subprocess
import sys

import pytest

from contracts import VaultError, VaultState
from deid.vault import keys as ways
from deid.vault.access import DesktopVault
from deid.vault.keys import KeyStoreUnavailable, MacKeychainStore, MemoryKeyStore, VaultKeys
from deid.vault.store import SqlCipherVault
from tests.support.vaults import NEW_PASSWORD, PASSWORD, vault_of_1_7_1

PIN, NEW_PIN, WRONG = "135790", "246802", "555123"
OLDER = {"vault-key", "pin-hash", "pin-attempts"}


class Fails:
    """Fails at call number `at`: once or from then on, before the call did anything or after."""

    def __init__(self) -> None:
        self.calls, self.at, self.lasting, self.after = 0, None, False, False

    def begin(self, at, lasting, after) -> None:
        self.calls, self.at, self.lasting, self.after = 0, at, lasting, after

    def end(self) -> bool:
        """Whether it failed at all."""
        failed, self.at = self.at is not None and self.calls >= self.at, None
        return failed

    def around(self, call, *args):
        self.calls += 1
        fails = self.at is not None and (self.calls == self.at or self.lasting and self.calls > self.at)
        if fails and not (self.after and self.calls == self.at):
            raise KeyStoreUnavailable("no")
        out = call(*args)
        if fails:
            raise KeyStoreUnavailable("no")
        return out


class Windows(MemoryKeyStore):
    def __init__(self) -> None:
        super().__init__()
        self.faults = Fails()

    def get(self, name):
        return self.faults.around(super().get, name)

    def set(self, name, value):
        self.faults.around(super().set, name, value)

    def delete(self, name):
        self.faults.around(super().delete, name)

    def started_again(self):
        return self

    def take(self, other) -> None:
        self._items = other.dump()

    def names(self) -> set:
        return set(self.dump())


class Mac(MacKeychainStore):
    """The Mac's store over a Keychain in memory: each call of its tool can fail."""

    def __init__(self, keychain=None, faults=None) -> None:
        super().__init__([sys.executable], legacy=None)
        self.keychain, self.faults = {} if keychain is None else keychain, faults or Fails()

    def _run(self, args, stdin=None):
        return self.faults.around(self._tool, args, stdin)

    def _tool(self, args, stdin):
        args = stdin.split() if stdin else args
        name, out, code = args[args.index("-a") + 1], "", 0
        if args[0] == "add-generic-password":
            self.keychain[name] = bytes.fromhex(args[args.index("-X") + 1]).decode()
        elif name not in self.keychain:
            code = 44
        elif args[0] == "delete-generic-password":
            del self.keychain[name]
        else:
            out = self.keychain[name] + "\n"
        return subprocess.CompletedProcess(args, code, out, "")

    def started_again(self):
        return Mac(self.keychain, self.faults)

    def take(self, other) -> None:
        self.keychain.update(other.keychain)

    def names(self) -> set:
        return set(self.started_again()._load()) | {n for n in self.keychain if n not in self.SLOTS}


STORES = pytest.mark.parametrize("kind", [Windows, Mac])
FAULTS = pytest.mark.parametrize("lasting, after", [(False, False), (False, True), (True, False), (True, True)])


def refused(action, *args) -> str | None:
    try:
        action(*args)
    except VaultError as exc:
        return exc.code
    return None


def _again(vault) -> DesktopVault:
    """The app started again on the same computer."""
    vault.close()
    return DesktopVault(vault._path, vault._store.started_again())


def _opens(vault, password, pin, not_password, not_pin) -> None:
    """Exactly this password and this PIN open the vault, at this start of the app and at the next."""
    for _ in range(2):
        vault = _again(vault)
        assert vault.unlock_with() == "password"
        assert refused(vault.sign_in, not_password) == "wrong_password"
        assert refused(vault.sign_in, password) is None and vault.codes()[0]["value"] == "Lucia Haddad"
        assert refused(vault.check_pin, not_pin) == "wrong_pin" and refused(vault.check_pin, pin) is None
        vault.lock()
        assert refused(vault.unlock, pin) is None
    assert vault._store.names() == {"sign-in"}                               # nothing of an older way, no count
    left = json.loads(vault._store.get("sign-in"))
    assert left.get("before") != {} and ("before" not in left or vault._db.password_entry() != left["salt"])


def _every_fault(make, work, check, lasting, after) -> int:
    """Does the work again and again on a fresh vault, with the next call of the key store failing each time."""
    for at in range(1, 400):
        vault = make(at)
        faults = vault._store.faults
        faults.begin(at, lasting, after)
        code = refused(work, vault)
        if not faults.end():
            assert code is None
            return at
        assert code in (None, "key_store_unavailable"), at
        check(vault, code is None)
    raise AssertionError("it never ends")


@pytest.fixture(scope="module")
def computers(tmp_path_factory):
    """One computer of each kind with a vault, and one with a vault of 1.7.1: made once, copied for each try."""
    made = {}

    def of(kind, older):
        if (kind, older) not in made:
            path, store = tmp_path_factory.mktemp("computer") / "vault.db", kind()
            if older:
                passphrase = vault_of_1_7_1(path, store, PIN, people=["Lucia Haddad"])[1]
                store.set("pin-hash", ways.hash_pin(PIN))                    # made as little work as the others here
            else:
                vault = DesktopVault(path, store)
                passphrase = vault.setup(PASSWORD, PIN, 365)
                vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
                vault.close()
            made[kind, older] = path.parent, store, passphrase
        return made[kind, older]
    return of


@pytest.fixture()
def made(tmp_path, computers):
    """An app that is open on a computer of its own; with `older`, one that waits for its first password."""
    def make(kind, name, older=False):
        folder, store, passphrase = computers(kind, older)
        copy = kind()
        copy.take(store)
        vault = DesktopVault(shutil.copytree(folder, tmp_path / str(name)) / "vault.db", copy)
        if older:
            vault.unlock(PIN)
        else:
            vault.sign_in(PASSWORD)
        vault.passphrase = passphrase
        return vault
    return make


@STORES
@FAULTS
def test_f08_a_password_is_changed_or_it_is_not(made, kind, lasting, after):
    def check(vault, worked):
        passphrase = vault.passphrase
        assert vault.state() is VaultState.UNLOCKED and refused(vault.check_pin, PIN) is None
        _opens(vault, *((NEW_PASSWORD, PIN, PASSWORD, WRONG) if worked else (PASSWORD, PIN, NEW_PASSWORD, WRONG)))
        moved = DesktopVault(vault._path, MemoryKeyStore())
        assert refused(moved.recover, passphrase, PASSWORD, PIN) is None
        moved.close()

    assert _every_fault(lambda at: made(kind, at), lambda v: v.change_password(PASSWORD, NEW_PASSWORD), check, lasting, after) > 5


@STORES
@FAULTS
@pytest.mark.parametrize("waiting", [False, True])
def test_f08_recovery_sets_the_password_and_the_pin_or_neither(made, kind, lasting, after, waiting):
    """Also while a wait after five wrong passwords runs: the new password opens the vault at once."""
    def make(at):
        vault = made(kind, at)
        passphrase, vault = vault.passphrase, _again(vault)
        vault.passphrase = passphrase
        for _ in range(5 if waiting else 0):
            refused(vault.sign_in, "another one")
        return vault

    def check(vault, worked):
        if waiting and not worked:
            vault = _again(vault)
            assert refused(vault.sign_in, PASSWORD) in ("password_locked", None)
            vault._store.delete("password-attempts")
        else:
            _opens(vault, *((NEW_PASSWORD, NEW_PIN, PASSWORD, PIN) if worked else (PASSWORD, PIN, NEW_PASSWORD, NEW_PIN)))

    work = lambda v: v.recover(v.passphrase, NEW_PASSWORD, NEW_PIN)  # noqa: E731
    assert _every_fault(make, work, check, lasting, after) > 5


@STORES
@FAULTS
def test_f08_recovery_on_another_computer(made, kind, lasting, after):
    def make(at):
        here = made(kind, at)
        here.close()
        moved = DesktopVault(here._path, kind())
        moved.passphrase = here.passphrase
        return moved

    def check(vault, worked):
        if worked:
            return _opens(vault, NEW_PASSWORD, NEW_PIN, PASSWORD, PIN)
        again = _again(vault)
        assert refused(again.sign_in, NEW_PASSWORD) in ("recovery_needed", "wrong_password")
        assert refused(again.recover, vault.passphrase, PASSWORD, PIN) is None
        _opens(again, PASSWORD, PIN, NEW_PASSWORD, NEW_PIN)

    _every_fault(make, lambda v: v.recover(v.passphrase, NEW_PASSWORD, NEW_PIN), check, lasting, after)


@STORES
@FAULTS
def test_f08_the_first_password_of_an_older_vault_is_chosen_or_it_is_not(made, kind, lasting, after):
    def check(vault, worked):
        if not worked:
            assert refused(vault.choose_password, PASSWORD) is None          # the screen is still there: once more
            vault.close()
            assert vault.unlock_with() == "password"
            return
        _opens(vault, PASSWORD, PIN, NEW_PASSWORD, WRONG)

    def check_later(vault, worked):
        if worked:
            return _opens(vault, PASSWORD, PIN, NEW_PASSWORD, WRONG)
        again = _again(vault)
        assert again.unlock_with() == "earlier_pin" and refused(again.sign_in, PASSWORD) is not None
        assert refused(again.unlock, WRONG) == "wrong_pin" and refused(again.unlock, PIN) is None
        assert refused(again.choose_password, NEW_PASSWORD) is None
        _opens(again, NEW_PASSWORD, PIN, PASSWORD, WRONG)

    for each in (check, check_later):
        assert _every_fault(lambda at: made(kind, f"{each.__name__}-{at}", older=True),  # noqa: B023
                            lambda v: v.choose_password(PASSWORD), each, lasting, after) > 5


@STORES
@FAULTS
def test_f08_a_set_up_is_done_or_nothing_is_there(tmp_path, kind, lasting, after):
    def work(vault):
        vault.passphrase = None
        vault.passphrase = vault.setup(PASSWORD, PIN, 365)

    def check(vault, worked):
        if not worked:
            vault = _again(vault)
            assert vault.state() is VaultState.NOT_SET_UP
            vault.setup(PASSWORD, PIN, 365)
        vault.token_for("PATIENT", "Lucia Haddad", "doc-1")
        _opens(vault, PASSWORD, PIN, NEW_PASSWORD, WRONG)

    _every_fault(lambda at: DesktopVault(tmp_path / str(at) / "vault.db", kind()), work, check, lasting, after)


@STORES
@pytest.mark.parametrize("after", [False, True])
def test_f08_the_entry_alone_is_changed_or_it_is_not(kind, after):
    """`keep` for itself, with a store that fails once."""
    key = bytes(range(32))
    for at in range(1, 400):
        store = kind()
        keys = VaultKeys(store)
        keys.keep(key, PASSWORD)
        store.faults.begin(at, False, after)
        try:
            keys.keep(key, NEW_PASSWORD)
            right, wrong = NEW_PASSWORD, PASSWORD
        except KeyStoreUnavailable:
            right, wrong = PASSWORD, NEW_PASSWORD
        if not store.faults.end():
            return
        again = VaultKeys(store.started_again())
        assert again.key_for(right) == key and again.key_for(wrong) is None, at
    raise AssertionError("it never ends")


@STORES
@FAULTS
def test_f08_a_right_password_opens_the_vault_or_leaves_it_closed(made, kind, lasting, after):
    def make(at):
        vault = made(kind, at)
        vault.close()
        vault._store = vault._keys._store = vault._store.started_again()
        return vault

    def check(vault, worked):
        assert (vault.state() is VaultState.UNLOCKED) is worked
        _opens(vault, PASSWORD, PIN, NEW_PASSWORD, WRONG)

    _every_fault(make, lambda v: v.sign_in(PASSWORD), check, lasting, after)


@pytest.mark.parametrize("work", ["change_password", "recover", "choose_password", "change_pin"])
def test_f08_a_vault_file_that_takes_no_change_keeps_everything(made, monkeypatch, work):
    """A full disk, for one: the PIN is in the file."""
    vault = made(Windows, work, older=work == "choose_password")
    before, given = vault._store.dump(), {"change_password": (PASSWORD, NEW_PASSWORD), "choose_password": (NEW_PASSWORD,),
                                          "recover": (vault.passphrase, NEW_PASSWORD, NEW_PIN),
                                          "change_pin": (PASSWORD, NEW_PIN)}[work]

    def full(self, name, value):
        raise OSError(28, "no space left on device")

    monkeypatch.setattr(SqlCipherVault, "_set_meta", full)
    with pytest.raises(OSError):
        getattr(vault, work)(*given)
    monkeypatch.undo()
    monkeypatch.setattr(ways, "_KDF", {"time_cost": 1, "memory_cost": 8, "parallelism": 1})
    assert vault._store.dump() == before
    if work == "choose_password":
        vault = _again(vault)
        assert vault.unlock_with() == "earlier_pin" and refused(vault.unlock, PIN) is None
        return
    assert refused(vault.check_pin, NEW_PIN) == "wrong_pin" and refused(vault.check_pin, PIN) is None
    _opens(vault, PASSWORD, PIN, NEW_PASSWORD, NEW_PIN)


@pytest.mark.parametrize("call, args", [("get_password", ()), ("set_password", ("v",)), ("delete_password", ())])
def test_f08_whatever_windows_answers_is_a_key_store_that_does_not_answer(monkeypatch, call, args):
    def fails(*_):
        raise OSError("CredWrite: blue kettle seven")

    monkeypatch.setattr(ways.keyring, call, fails)
    store = object.__new__(ways.KeyringKeyStore)
    with pytest.raises(KeyStoreUnavailable) as told:
        getattr(store, call.split("_")[0])("sign-in", *args)
    assert "kettle" not in str(told.value) and told.value.__suppress_context__


# -- another running copy ------------------------------------------------------------------------------------
def test_f08_a_right_password_leaves_a_change_under_way_in_another_copy_alone(made, monkeypatch):
    """The old password still counts while the other copy is changing it, and typing it here undoes nothing there."""
    one = made(Windows, "meanwhile")
    two, real = DesktopVault(one._path, one._store), SqlCipherVault.name_password

    def meanwhile(self, *args):
        assert two._keys.key_for(NEW_PASSWORD) is None and two._keys.key_for(PASSWORD) is not None
        real(self, *args)
        assert two._keys.key_for(PASSWORD) is None and two._keys.key_for(NEW_PASSWORD) is not None

    monkeypatch.setattr(SqlCipherVault, "name_password", meanwhile)
    one.change_password(PASSWORD, NEW_PASSWORD)
    monkeypatch.undo()
    monkeypatch.setattr(ways, "_KDF", {"time_cost": 1, "memory_cost": 8, "parallelism": 1})
    _opens(one, NEW_PASSWORD, PIN, PASSWORD, WRONG)


def test_f08_a_password_another_copy_changed_is_wrong_here_at_once(made):
    """Each check reads the key store again: the Mac's store remembers its entries."""
    one = made(Mac, "both")
    two = DesktopVault(one._path, one._store.started_again())
    two.sign_in(PASSWORD)
    one.change_password(PASSWORD, NEW_PASSWORD)
    assert refused(two.change_pin, PASSWORD, NEW_PIN) == "wrong_password"
    assert refused(two.change_password, PASSWORD, "yellow cup nine") == "wrong_password"
    with pytest.raises(VaultError, match="wrong_password"), two.opened_once(PASSWORD):
        raise AssertionError("not reached")
    assert refused(two.change_pin, NEW_PASSWORD, NEW_PIN) is None
    _opens(one, NEW_PASSWORD, NEW_PIN, PASSWORD, PIN)


# -- what 1.3.0 left in the Mac's Keychain --------------------------------------------------------------------
class Asks(Mac):
    """The Mac asks the person before one of the three older entries is deleted, and here the person refuses at first."""

    asked, allowed = 0, False

    def _tool(self, args, stdin):
        name = args[args.index("-a") + 1] if not stdin else ""
        if name in OLDER and name in self.keychain:
            assert "-w" not in args, "reading the key itself would ask"
            if args[0] == "delete-generic-password":
                Asks.asked += 1
                if not Asks.allowed:
                    return subprocess.CompletedProcess(args, 128, "", "")
        return super()._tool(args, stdin)

    def started_again(self):
        return Asks(self.keychain, self.faults)


def test_f08_the_key_1_3_0_left_is_asked_about_once_at_each_start_until_it_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(Asks, "asked", 0)
    monkeypatch.setattr(Asks, "allowed", False)
    store = Asks()
    key, *_ = vault_of_1_7_1(tmp_path / "vault.db", store, PIN)
    store.keychain.update({"vault-key": key.hex(), "pin-hash": "x"})
    vault = DesktopVault(tmp_path / "vault.db", store)
    vault.unlock(PIN)
    assert Asks.asked == 0 and not vault.old_key_left()
    vault.choose_password(PASSWORD)
    for start in range(1, 4):
        for _ in range(3):                                                   # once at each start, whatever is done then
            assert Asks.asked == start and vault.old_key_left()
            vault.close()
            assert not vault.old_key_left()                                  # said in Settings only, which is open then
            vault.sign_in(PASSWORD)
        vault.change_password(PASSWORD, PASSWORD)
        assert Asks.asked == start
        vault = _again(vault)
        assert vault.unlock_with() == "password" and Asks.asked == start     # the status asks nothing
        vault.sign_in(PASSWORD)
    monkeypatch.setattr(Asks, "allowed", True)
    vault = _again(vault)
    vault.sign_in(PASSWORD)
    assert not OLDER & set(store.keychain) and not vault.old_key_left() and Asks.asked == 6
    vault = _again(vault)
    vault.sign_in(PASSWORD)
    assert Asks.asked == 6 and not vault.old_key_left()
