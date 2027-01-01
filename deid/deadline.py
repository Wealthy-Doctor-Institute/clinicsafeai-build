"""
The time limit of a check, asked about inside the work on one unit (R4.6).

A file written without blank lines is one unit, so a limit looked at between units never stops it (F-37).
The engine sets the limit around the work on a unit; the steps that take long call `check`.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_LIMIT: ContextVar[float | None] = ContextVar("deid_deadline", default=None)


class TimedOut(BaseException):
    """The limit has passed. A BaseException: a detector's `except Exception` must not take it for its own failure."""


@contextmanager
def until(deadline: float | None) -> Iterator[None]:
    """
    Set the limit for the work inside.

    Args:
        deadline (float | None): A `time.monotonic` value; None for no limit.
    """
    token = _LIMIT.set(deadline)
    try:
        yield
    finally:
        _LIMIT.reset(token)


def check() -> None:
    """
    Stop the work when the limit has passed.

    Raises:
        TimedOut: The limit set by `until` has passed.
    """
    limit = _LIMIT.get()
    if limit is not None and time.monotonic() >= limit:
        raise TimedOut
