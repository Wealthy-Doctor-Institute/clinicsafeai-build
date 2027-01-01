"""The power goes just after something was written (R7.5, R1.3): what was written is on the disk before it takes the place of
what was there. Without that, Windows and macOS may keep the new name and lose what is in the file: an empty recovery
file, an empty History. Invented people only."""

import json
import os
from pathlib import Path

import pytest

from app.engine import workspace
from deid.vault.clinic import new_recovery, open_clinic_vault
from deid.vault.keys import MemoryKeyStore
from deid.vault.store import create_vault, recover_vault


@pytest.fixture()
def disk(monkeypatch):
    """What reached the disk, by file, at the moment each file got its name."""
    kept, named, fsync, replace = {}, {}, os.fsync, os.replace

    def flushed(fd):
        fsync(fd)
        kept[os.fstat(fd).st_ino] = os.fstat(fd).st_size

    def renamed(source, target, **kw):
        named[Path(target).name] = kept.get(os.stat(source).st_ino)
        replace(source, target, **kw)

    monkeypatch.setattr(os, "fsync", flushed)
    monkeypatch.setattr(os, "replace", renamed)
    return named


def test_r7_5_the_recovery_file_is_on_the_disk_before_the_passphrase_is_shown(tmp_path, disk):
    path, store = tmp_path / "vault.db", MemoryKeyStore()
    vault, _, passphrase = create_vault(path, store, "blue kettle seven", "135790", 365)
    vault.close()
    record = path.with_name("vault.db.recovery")
    assert disk[record.name] == record.stat().st_size
    if os.name == "posix":
        assert record.stat().st_mode & 0o777 == 0o600
    recover_vault(path, MemoryKeyStore(), passphrase, "green lamp twelve", "246802")[0].close()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["vault.db", "vault.db.recovery"]


def test_r7_5_so_is_a_new_one_of_the_clinics_server(tmp_path, disk):
    path, store = tmp_path / "vault.db", MemoryKeyStore()
    open_clinic_vault(path, store).close()
    new_recovery(path, store)
    assert disk["vault.db.recovery"] == path.with_name("vault.db.recovery").stat().st_size


def test_d35_history_and_the_servers_address_are_too(tmp_path, disk):
    workspace._write_atomic(tmp_path / "history.json", {"records": []})
    assert disk["history.json"] == (tmp_path / "history.json").stat().st_size and json.loads((tmp_path / "history.json").read_text())
