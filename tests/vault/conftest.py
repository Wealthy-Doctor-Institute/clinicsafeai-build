"""These tests ask what happens when something goes wrong, over many cases, and not how strong a hash is: hashing costs as
little as it can here. The settings of the product are checked in tests/test_vault_keys.py."""

from functools import partial

import pytest

from deid.vault import keys


@pytest.fixture(autouse=True)
def cheap_hashes(monkeypatch):
    monkeypatch.setattr(keys, "_KDF", {"time_cost": 1, "memory_cost": 8, "parallelism": 1})
    monkeypatch.setattr(keys, "PasswordHasher", partial(keys.PasswordHasher, time_cost=1, memory_cost=8, parallelism=1))
