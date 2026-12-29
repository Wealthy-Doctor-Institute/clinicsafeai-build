"""JSON adapter (contract 0.3.0, decision D-32), in memory.

Every value becomes one visible text unit, "path: value", in file order, so the detectors see each
value with its key ("patient/mrn: 4482913"); keys are checked like the values. Keys are joined
with "/" (as in a JSON Pointer), not ".", because "patient.ph" reads as a web address. A download
is JSON with the same structure (json_writer.py), or Markdown or plain text with one line per
value. Duplicate keys are kept, not merged.
"""

from __future__ import annotations

import json

from contracts import CanonicalDocument, Locator

from ._text import plain_breaks
from .csv_adapter import MAX_CELLS, TOO_MANY_CELLS
from .inventory import TOO_LARGE, UNREADABLE_ENCODING, UNREADABLE_FILE, Inventory

MAX_DEPTH = 64
SEPARATOR = "/"                       # between the keys of a path
TOO_DEEP = "This file is nested too deeply to check."


class _Object(list):
    """The members of a JSON object, in order, duplicates included."""


class _TooDeep(Exception):
    pass


class _TooMany(Exception):
    pass


def _scalar(value) -> str:
    if isinstance(value, str):
        return plain_breaks(value)
    return json.dumps(value, ensure_ascii=False)


class JsonAdapter:
    """Implements contracts.DocumentAdapter for .json files."""

    source_type = "json"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            inv.block(UNREADABLE_ENCODING)
            return inv.document()
        try:
            value = json.loads(text, object_pairs_hook=_Object)
        except (ValueError, RecursionError):
            inv.block(UNREADABLE_FILE)
            return inv.document()
        try:
            self._walk(value, "", 0, inv)
        except _TooDeep:
            inv.units.clear()
            inv.block(TOO_DEEP)
        except _TooMany:
            inv.units.clear()
            inv.block(TOO_MANY_CELLS)
        except MemoryError:
            inv.units.clear()
            inv.block(TOO_LARGE)
        return inv.document()

    def _walk(self, value, path: str, depth: int, inv: Inventory) -> None:
        if depth > MAX_DEPTH:
            raise _TooDeep
        if len(inv.units) >= MAX_CELLS:
            raise _TooMany
        if isinstance(value, _Object):
            if not value:
                self._add(path, "{}", inv)
            for key, item in value:
                self._walk(item, f"{path}{SEPARATOR}{key}" if path else key, depth + 1, inv)
        elif isinstance(value, list):
            if not value:
                self._add(path, "[]", inv)
            for index, item in enumerate(value):
                self._walk(item, f"{path}[{index}]", depth + 1, inv)
        else:
            self._add(path, _scalar(value), inv)

    @staticmethod
    def _add(path: str, value: str, inv: Inventory) -> None:
        text = f"{path}: {value}" if path else value
        if text.strip():
            inv.add(text, Locator("text", paragraph=len(inv.units)))
