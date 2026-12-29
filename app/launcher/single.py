"""One copy of the app at a time (R1.1, D-56).

The app takes up to a minute to start, so people open it a second time; a second copy loads the
models again (gigabytes of memory) and shows a second window on the same saved names. The window's
process therefore holds a lock on a small empty file, which the operating system lets go when the
process ends, however it ends. Nothing is written to the file."""

from __future__ import annotations

import os
import time
from pathlib import Path

try:
    import msvcrt
except ImportError:                      # macOS and Linux
    msvcrt = None
    import fcntl

_RETRY_SECONDS = 0.25


class SingleInstance:
    """The place of the one running copy. `acquire()` takes it, or answers that another copy has it."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._file: int | None = None

    def acquire(self, wait: float) -> bool:
        """
        Takes the place.

        Args:
            wait (float): Seconds to wait for a copy that is closing.

        Returns:
            bool: False when another copy still has the place. True also when the file cannot be
            opened: a full or odd disk must not keep the only copy from starting.
        """
        try:
            handle = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        except OSError:
            return True
        until = time.monotonic() + wait
        while not _lock(handle):
            if time.monotonic() >= until:
                os.close(handle)
                return False
            time.sleep(_RETRY_SECONDS)
        self._file = handle
        return True

    def release(self) -> None:
        """Lets the place go. Closing the file is enough on every system."""
        handle, self._file = self._file, None
        if handle is not None:
            os.close(handle)


def _lock(handle: int) -> bool:
    """Locks an open file without waiting; False when another process or handle has it."""
    try:
        if msvcrt is not None:
            msvcrt.locking(handle, msvcrt.LK_NBLCK, 1)
        else:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True
