"""
Places in one text, looked up without reading all of them.

A file written without blank lines is one unit, so the places found in it grow with its length. Asking
"is this place inside one of those" by reading them all takes the square of that length (F-37).
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right


class Covered:
    """The union of the ranges added so far, kept sorted and apart."""

    def __init__(self, ranges=()) -> None:
        self._starts: list[int] = []
        self._ends: list[int] = []
        for start, end in ranges:
            self.add(start, end)

    def add(self, start: int, end: int) -> None:
        """
        Add a range, joined with those it overlaps.

        Args:
            start (int): First character.
            end (int): Character after the last.
        """
        first = bisect_right(self._ends, start)            # the first that ends behind the start
        last = bisect_left(self._starts, end)              # past the last that starts before the end
        if first < last:
            start, end = min(start, self._starts[first]), max(end, self._ends[last - 1])
        self._starts[first:last] = [start]
        self._ends[first:last] = [end]

    def overlaps(self, start: int, end: int) -> bool:
        """
        Whether any character of [start, end) is covered.

        Args:
            start (int): First character.
            end (int): Character after the last.

        Returns:
            bool: True when a range reaches into it.
        """
        first = bisect_right(self._ends, start)
        return first < len(self._starts) and self._starts[first] < end

    def within(self, start: int, end: int) -> list[tuple[int, int]]:
        """
        The joined ranges that reach into [start, end).

        Args:
            start (int): First character.
            end (int): Character after the last.

        Returns:
            list[tuple[int, int]]: Ranges in order.
        """
        first, last = bisect_right(self._ends, start), bisect_left(self._starts, end)
        return list(zip(self._starts[first:last], self._ends[first:last]))
