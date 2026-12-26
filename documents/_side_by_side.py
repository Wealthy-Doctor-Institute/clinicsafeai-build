"""Reading several pages at once (NFR-002, D-58).

Tesseract reads one page on one core, so a scan of many pages is read as many pages at a time as the
computer has cores. The answers come back in the order of the pages, and only a few pages are ever in
memory at once.
"""

from __future__ import annotations

import os
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar

Item, Answer = TypeVar("Item"), TypeVar("Answer")

MOST_AT_ONCE = 4                      # a page to read is up to 60 MB of pixels


def side_by_side(work: Callable[[Item], Answer], items: Iterable[Item]) -> Iterator[tuple[Item, Answer]]:
    """
    `work(item)` for every item, several at a time.

    Args:
        work (Callable): Work that leaves Python free: Tesseract, or drawing a page.
        items (Iterable): Taken one by one, a few ahead of the answers, on the caller's thread.

    Yields:
        tuple: Each item with its answer, in the order of `items`. An exception, of `work` or of `items`,
        is raised after the answers to every item before it.
    """
    at_once = max(1, min(MOST_AT_ONCE, os.cpu_count() or 1))
    failure = None
    source = iter(items)
    waiting: deque = deque()
    with ThreadPoolExecutor(at_once, "clinicsafeai-pages") as pool:
        try:
            while True:
                try:
                    item = next(source)
                except StopIteration:
                    break
                except Exception as exc:
                    failure = exc
                    break
                waiting.append((item, pool.submit(work, item)))
                if len(waiting) > at_once:
                    done, answer = waiting.popleft()
                    yield done, answer.result()
            while waiting:
                done, answer = waiting.popleft()
                yield done, answer.result()
        finally:
            for _, answer in waiting:
                answer.cancel()
    if failure is not None:
        raise failure
