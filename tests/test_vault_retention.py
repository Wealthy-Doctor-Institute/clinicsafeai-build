"""Daily retention job (R7.4). Synthetic data only."""

import secrets
from datetime import datetime, timedelta, timezone

import pytest

from deid.vault import SqlCipherVault, purge_if_due

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def vault(tmp_path):
    with SqlCipherVault.create(tmp_path / "clinic.vault", secrets.token_bytes(32), retention_days=30) as v:
        yield v


def test_r7_4_purge_runs_at_most_once_a_day(vault):
    vault.token_for("PATIENT", "Maria Gonzalez", "doc-1", now=NOW - timedelta(days=31))
    first = purge_if_due(vault, now=NOW)
    assert first == {"documents": 0, "tokens": 1, "decisions": 0}
    vault.token_for("PATIENT", "Owen Bradley", "doc-2", now=NOW - timedelta(days=31))
    assert purge_if_due(vault, now=NOW + timedelta(hours=23)) is None          # not due yet
    assert purge_if_due(vault, now=NOW + timedelta(hours=24)) == {"documents": 0, "tokens": 1, "decisions": 0}


def test_r7_4_a_shorter_retention_period_applies_at_the_next_purge(vault):
    token = vault.token_for("PATIENT", "Maria Gonzalez", "doc-1", now=NOW - timedelta(days=10))
    vault.store_document("doc-1", "a" * 64, "txt", b"Patient: Maria Gonzalez", now=NOW - timedelta(days=10))
    assert purge_if_due(vault, now=NOW) == {"documents": 0, "tokens": 0, "decisions": 0}
    vault.set_retention_days(7)
    removed = purge_if_due(vault, now=NOW + timedelta(days=1))
    assert removed == {"documents": 1, "tokens": 1, "decisions": 0} and vault.restore(token)[2] == [token]


def test_r7_4_purge_result_has_counts_only(vault):
    vault.token_for("PATIENT", "Maria Gonzalez", "doc-1", now=NOW - timedelta(days=31))
    result = purge_if_due(vault, now=NOW)
    assert set(result) == {"documents", "tokens", "decisions"} and all(isinstance(v, int) for v in result.values())
