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
    assert list(items) == ["ClinicSafeAI/vault-store"]
    item = items["ClinicSafeAI/vault-store"]
    assert item["any_app"] is True and item["label"] == "ClinicSafeAI"
    stored = json.loads(bytes.fromhex(item["hex"]))
    assert set(stored) == {"vault-key", "pin-hash"} and len(bytes.fromhex(stored["vault-key"])) == 32


def test_d42_secrets_never_appear_on_a_command_line(tool):
    tool_dir, command = tool
    store = MacKeychainStore(command, legacy=None)
    store.set("vault-key", "ab" * 32)
    store.set("pin-hash", "$argon2id$v=19$synthetic")
    data = json.dumps({"pin-hash": "$argon2id$v=19$synthetic", "vault-key": "ab" * 32}, separators=(",", ":"),
                      sort_keys=True)
    for line in command_lines(tool_dir):
        joined = " ".join(line)
        assert "ab" * 32 not in joined and "argon2id" not in joined and data.encode().hex() not in joined


def test_d42_a_restart_reads_back_what_was_written_including_a_pin_lock(tool):
    _, command = tool
    first = VaultKeys(MacKeychainStore(command, legacy=None))
    key = first.create_vault_key()
    first.set_pin(PIN)
    for _ in range(5):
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
    assert json.loads(bytes.fromhex(keychain(tool_dir)["ClinicSafeAI/vault-store"]["hex"]))["pin-hash"] == "$argon2id$v=19$older"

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
