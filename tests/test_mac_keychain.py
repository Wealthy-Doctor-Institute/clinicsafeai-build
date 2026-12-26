"""D-42: on macOS the vault key, PIN hash and PIN attempts live in one login-Keychain item that the
app reads without a confirmation window. Synthetic data only.

The real Keychain is never touched: a stand-in for /usr/bin/security keeps its items in a JSON file
and logs the command line of every call, so the tests also run on Linux and Windows.
"""

import json
import sys
from datetime import datetime, timezone

import pytest

from deid.vault import KeyStoreUnavailable, MemoryKeyStore, VaultKeys
from deid.vault import keys as keys_module
from deid.vault.keys import MacKeychainStore

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
PIN = "738291"

FAKE_SECURITY = r'''
import json, pathlib, shlex, sys

HERE = pathlib.Path(__file__).parent
STATE, ARGV = HERE / "keychain.json", HERE / "argv.log"
DROP_WRITES = (HERE / "drop-writes").exists()
items = json.loads(STATE.read_text()) if STATE.exists() else {}
with ARGV.open("a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")      # the command line other processes could see


def run(args):
    cmd, rest, opts, flags, i = args[0], args[1:], {}, set(), 0
    while i < len(rest):
        if rest[i] in ("-U", "-A") or (rest[i] == "-w" and cmd == "find-generic-password"):
            flags.add(rest[i]); i += 1
        else:
            opts[rest[i]] = rest[i + 1]; i += 2
    key = opts["-s"] + "/" + opts["-a"]
    if cmd == "find-generic-password":
        if key not in items:
            print("security: The specified item could not be found in the keychain.", file=sys.stderr)
            return 44
        print(bytes.fromhex(items[key]["hex"]).decode())
        return 0
    if cmd == "delete-generic-password":
        if key not in items:
            return 44
        del items[key]
        return 0
    if cmd == "add-generic-password":
        if DROP_WRITES or (key in items and "-U" not in flags):
            return 45
        items[key] = {"hex": opts["-X"], "any_app": "-A" in flags, "label": opts.get("-l")}
        return 0
    return 2


if sys.argv[1:] == ["-i"]:
    for line in sys.stdin:
        if line.strip():
            with (HERE / "stdin.log").open("a") as log:
                log.write(line)
            run(shlex.split(line))
    code = 0            # like the real tool: a failed command in interactive mode is not the exit code
else:
    code = run(sys.argv[1:])
STATE.write_text(json.dumps(items))
sys.exit(code)
'''


class Refuses:
    """A legacy store whose reads are declined, as when the Keychain window is cancelled."""

    def get(self, name):
        raise RuntimeError("declined")

    def set(self, name, value):
        raise AssertionError("never written")

    def delete(self, name):
        raise AssertionError("never deleted")


class Untouched(Refuses):
    def get(self, name):
        raise AssertionError("the older layout is read only when the new item is missing")


@pytest.fixture()
def tool(tmp_path):
    script = tmp_path / "security.py"
    script.write_text(FAKE_SECURITY)
    return tmp_path, [sys.executable, str(script)]


def keychain(tool_dir):
    path = tool_dir / "keychain.json"
    return json.loads(path.read_text()) if path.exists() else {}


def command_lines(tool_dir):
    return [json.loads(line) for line in (tool_dir / "argv.log").read_text().splitlines()]


def test_d42_every_entry_is_one_item_the_app_reads_without_a_confirmation_window(tool):
    tool_dir, command = tool
    keys = VaultKeys(MacKeychainStore(command, legacy=None))
    keys.create_vault_key()
    keys.set_pin(PIN)
    assert keys.check_pin("000000", now=NOW) is False          # writes the attempt count
    assert keys.check_pin(PIN, now=NOW) is True

    items = keychain(tool_dir)
    assert len(items) == 1 and next(iter(items)).startswith("ClinicSafeAI/vault-store-")
    item = next(iter(items.values()))
    assert item["any_app"] is True and item["label"] == "ClinicSafeAI"
    stored = json.loads(bytes.fromhex(item["hex"]))["items"]
    assert set(stored) == {"vault-key", "pin-hash"} and len(bytes.fromhex(stored["vault-key"])) == 32


def test_d42_secrets_never_appear_on_a_command_line(tool):
    tool_dir, command = tool
    store = MacKeychainStore(command, legacy=None)
    store.set("vault-key", "ab" * 32)
    store.set("pin-hash", "$argon2id$v=19$synthetic")
    for line in command_lines(tool_dir):
        joined = " ".join(line)
        assert "ab" * 32 not in joined and "argon2id" not in joined and "-X" not in joined


def test_d42_a_restart_reads_back_what_was_written_including_a_pin_lock(tool):
    _, command = tool
    first = VaultKeys(MacKeychainStore(command, legacy=None))
    key = first.create_vault_key()
    first.set_pin(PIN)
    for _ in range(4):
        first.check_pin("000000", now=NOW)
    with pytest.raises(keys_module.PinLocked):
        first.check_pin("000000", now=NOW)

    again = VaultKeys(MacKeychainStore(command, legacy=Untouched()))
    assert again.vault_key() == key
    with pytest.raises(keys_module.PinLocked):
        again.check_pin(PIN, now=NOW)


def test_d42_the_older_three_item_layout_is_moved_once_without_deleting_it(tool):
    tool_dir, command = tool
    legacy = MemoryKeyStore()
    legacy.set("vault-key", "cd" * 32)
    legacy.set("pin-hash", "$argon2id$v=19$older")

    store = MacKeychainStore(command, legacy=legacy)
    assert store.get("vault-key") == "cd" * 32
    assert legacy.dump() == {"vault-key": "cd" * 32, "pin-hash": "$argon2id$v=19$older"}   # untouched: deleting asks again
    stored = json.loads(bytes.fromhex(next(iter(keychain(tool_dir).values()))["hex"]))["items"]
    assert stored["pin-hash"] == "$argon2id$v=19$older"

    assert MacKeychainStore(command, legacy=Untouched()).get("pin-hash") == "$argon2id$v=19$older"


def test_d42_a_declined_older_entry_leaves_the_store_empty_so_the_recovery_passphrase_opens_the_vault(tool):
    tool_dir, command = tool
    store = MacKeychainStore(command, legacy=Refuses())
    assert store.get("vault-key") is None
    assert keychain(tool_dir) == {}
    store.set("vault-key", "ef" * 32)                            # what recovery does
    assert MacKeychainStore(command, legacy=Untouched()).get("vault-key") == "ef" * 32


def test_d42_deleting_the_last_entry_removes_the_item(tool):
    tool_dir, command = tool
    keys = VaultKeys(MacKeychainStore(command, legacy=None))
    keys.create_vault_key()
    keys.set_pin(PIN)
    keys.forget()
    assert keychain(tool_dir) == {}


def test_d42_a_write_the_keychain_did_not_keep_fails_closed(tool):
    tool_dir, command = tool
    (tool_dir / "drop-writes").write_text("")
    store = MacKeychainStore(command, legacy=None)
    with pytest.raises(KeyStoreUnavailable) as caught:
        store.set("vault-key", "ab" * 32)
    assert "ab" * 32 not in str(caught.value)


def test_d42_a_missing_security_tool_means_no_key_store(tmp_path):
    with pytest.raises(KeyStoreUnavailable):
        MacKeychainStore([str(tmp_path / "no-such-tool")], legacy=None)


def test_d42_macos_uses_the_single_item_store_and_windows_keeps_the_keyring_store(tool, monkeypatch):
    _, command = tool
    monkeypatch.setattr(keys_module, "SECURITY_TOOL", command)
    monkeypatch.setattr(keys_module.sys, "platform", "darwin")
    monkeypatch.setattr(keys_module, "KeyringKeyStore", lambda: (_ for _ in ()).throw(KeyStoreUnavailable("x")))
    assert isinstance(keys_module.os_key_store(), MacKeychainStore)

    monkeypatch.setattr(keys_module.sys, "platform", "win32")
    sentinel = object()
    monkeypatch.setattr(keys_module, "KeyringKeyStore", lambda: sentinel)
    assert keys_module.os_key_store() is sentinel


def test_d42_an_item_is_never_changed_in_place(tool):
    """Changing an existing item asks for permission even when any app may read it; with no one to
    answer, the call and every later write wait for ever (build machine, 2026-12-04)."""
    tool_dir, command = tool
    keys = VaultKeys(MacKeychainStore(command, legacy=None))
    keys.create_vault_key()
    keys.set_pin(PIN)
    for _ in range(3):
        keys.check_pin("000000", now=NOW)
    written = (tool_dir / "stdin.log").read_text().splitlines()
    assert len(written) >= 5 and all(" -U" not in line for line in written)
    assert all("-U" not in line for line in command_lines(tool_dir))
    assert len(keychain(tool_dir)) == 1                                   # the older copy is deleted each time


def test_d42_a_crash_between_writing_the_new_copy_and_deleting_the_old_one_keeps_the_newest(tool):
    tool_dir, command = tool
    first = MacKeychainStore(command, legacy=None)
    first.set("vault-key", "ab" * 32)
    old = dict(keychain(tool_dir))
    first.set("pin-hash", "$argon2id$v=19$newer")
    state = {**old, **keychain(tool_dir)}                                 # as if the delete never ran
    (tool_dir / "keychain.json").write_text(json.dumps(state))
    assert len(state) == 2
    again = MacKeychainStore(command, legacy=Untouched())
    assert again.get("pin-hash") == "$argon2id$v=19$newer" and again.get("vault-key") == "ab" * 32
    again.set("pin-attempts", "{}")
    assert len(keychain(tool_dir)) == 1


# -- D-52: a slot without a vault key, a second look at the older entries, a second running copy ------
class Sometimes:
    """The older three items: refused while `refuse` is set (the Mac's window closed, or the password
    not accepted), readable afterwards. `asked` counts the looks."""

    def __init__(self, entries):
        self.entries, self.refuse, self.asked = dict(entries), True, 0

    def get(self, name):
        self.asked += 1
        if self.refuse:
            raise RuntimeError("declined")
        return self.entries.get(name)


OLDER = {"vault-key": "cd" * 32, "pin-hash": "$argon2id$v=19$older"}


def test_d52_a_slot_that_holds_no_vault_key_does_not_hide_the_older_entries(tool):
    """A tester's Mac, 2026-12-18: the Mac's window was refused, then one wrong recovery passphrase wrote
    its count into a slot. From then on the older entries, which hold the key, were never read."""
    tool_dir, command = tool
    first = MacKeychainStore(command, legacy=Refuses())
    assert first.get("vault-key") is None
    first.set("recovery-attempts", '{"failed": 1}')              # what a wrong recovery passphrase does

    older = MemoryKeyStore()
    for name, value in OLDER.items():
        older.set(name, value)
    again = MacKeychainStore(command, legacy=older)              # the app is opened again; the window is allowed
    assert again.get("vault-key") == OLDER["vault-key"] and again.get("pin-hash") == OLDER["pin-hash"]
    assert again.get("recovery-attempts") == '{"failed": 1}'     # the count is kept
    assert older.dump() == OLDER                                 # untouched: deleting asks again

    stored = json.loads(bytes.fromhex(next(iter(keychain(tool_dir).values()))["hex"]))["items"]
    assert set(stored) == {"vault-key", "pin-hash", "recovery-attempts"} and len(keychain(tool_dir)) == 1
    assert MacKeychainStore(command, legacy=Untouched()).get("vault-key") == OLDER["vault-key"]   # copied once


def test_d52_refused_older_entries_are_asked_for_once_until_a_second_look_is_wanted(tool):
    _, command = tool
    older = Sometimes(OLDER)
    store = MacKeychainStore(command, legacy=older)
    assert store.get("vault-key") is None
    asked = older.asked
    assert store.get("vault-key") is None and store.get("pin-hash") is None
    store.set("recovery-attempts", '{"failed": 1}')
    store.refresh()                                              # what another running copy wrote: no window
    assert store.get("vault-key") is None
    assert older.asked == asked                                  # no window at each status call or write

    older.refuse = False                                         # this time the password is accepted
    store.refresh(older=True)                                    # Unlock asks for a second look
    assert store.get("vault-key") == OLDER["vault-key"] and store.get("recovery-attempts") == '{"failed": 1}'


def test_d52_older_entries_without_a_vault_key_are_left_alone(tool):
    tool_dir, command = tool
    older = MemoryKeyStore()
    older.set("pin-attempts", '{"failed": 2}')
    store = MacKeychainStore(command, legacy=older)
    assert store.get("pin-attempts") is None and keychain(tool_dir) == {}


def test_d52_forgetting_a_key_that_came_from_the_older_entries_stays_forgotten(tool):
    """Setting up again after the vault file was deleted: the older key is cleared and does not come
    back while the new key is made, although the older items stay in the Keychain."""
    _, command = tool
    older = MemoryKeyStore()
    for name, value in OLDER.items():
        older.set(name, value)
    keys = VaultKeys(MacKeychainStore(command, legacy=older))
    assert keys.vault_key() == bytes.fromhex(OLDER["vault-key"])
    keys.forget()
    assert keys.vault_key() is None
    new = keys.create_vault_key()
    keys.set_pin(PIN)
    assert new != bytes.fromhex(OLDER["vault-key"])
    assert VaultKeys(MacKeychainStore(command, legacy=Untouched())).vault_key() == new


def test_d52_a_write_starts_from_what_the_keychain_holds_now(tool):
    """Two running copies (the installed app and one started from source, or the app twice): a wrong
    PIN counted in one must not undo a PIN changed in the other."""
    tool_dir, command = tool
    one = MacKeychainStore(command, legacy=None)
    one.set("vault-key", "ab" * 32)
    one.set("pin-hash", "$argon2id$v=19$first")
    two = MacKeychainStore(command, legacy=None)
    assert two.get("pin-hash") == "$argon2id$v=19$first"         # the second copy has read the store

    one.set("pin-hash", "$argon2id$v=19$changed")                # the PIN is changed in the first copy
    two.set("pin-attempts", '{"failed": 1}')                     # a wrong PIN is counted in the second

    assert two.get("pin-hash") == "$argon2id$v=19$changed"
    fresh = MacKeychainStore(command, legacy=Untouched())
    assert fresh.get("pin-hash") == "$argon2id$v=19$changed" and fresh.get("vault-key") == "ab" * 32
    assert fresh.get("pin-attempts") == '{"failed": 1}' and len(keychain(tool_dir)) == 1
    one.refresh()
    assert one.get("pin-attempts") == '{"failed": 1}'            # and the first copy sees it after a new look


def test_d52_what_one_copy_forgot_is_not_written_back_by_another(tool):
    tool_dir, command = tool
    one = MacKeychainStore(command, legacy=None)
    one.set("vault-key", "ab" * 32)
    one.set("pin-hash", "$argon2id$v=19$first")
    two = MacKeychainStore(command, legacy=None)
    assert two.get("vault-key") == "ab" * 32

    VaultKeys(one).forget()
    assert keychain(tool_dir) == {}
    two.set("recovery-attempts", '{"failed": 1}')
    assert two.get("vault-key") is None
    assert MacKeychainStore(command, legacy=None).get("vault-key") is None

    two.delete("recovery-attempts")
    two.delete("pin-attempts")                                   # not there: nothing to do, nothing written
    assert keychain(tool_dir) == {}


def test_d52_generation_numbers_keep_rising_across_copies(tool):
    tool_dir, command = tool
    one = MacKeychainStore(command, legacy=None)
    one.set("vault-key", "ab" * 32)
    two = MacKeychainStore(command, legacy=None)
    two.get("vault-key")
    for value in ("a", "b", "c"):
        one.set("pin-hash", value)
    two.set("pin-attempts", "{}")
    newest = json.loads(bytes.fromhex(next(iter(keychain(tool_dir).values()))["hex"]))
    assert newest["generation"] == 5 and newest["items"]["pin-hash"] == "c"   # 4 writes, then one more
