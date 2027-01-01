"""Daily retention job (R7.4). `purge_if_due` is called when the vault is opened and, while it stays
open, by the watch that also locks an idle app (`app/engine/main.py`); it deletes originals older than the clinic's retention period and tokens not used within it."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .store import SqlCipherVault

PURGE_INTERVAL = timedelta(hours=24)
USUAL_GAP = timedelta(days=31)           # after a longer one the clock may be wrong: it is believed a day later


def purge_if_due(vault: SqlCipherVault, now: datetime | None = None) -> dict[str, int] | None:
    """Run the purge if 24 hours have passed since the last one. Returns the counts of deleted
    rows (safe for the audit record), or None when it was not due, or when so much time seems to have
    passed that the computer's clock may be wrong: then it runs once the clock has gone on for a day."""
    moment = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    last = vault.last_purge()
    if last is not None and moment - last < PURGE_INTERVAL:
        return None
    if last is not None and moment - last > USUAL_GAP and not vault.clock_holds(moment):
        return None
    return vault.purge(now=moment)
