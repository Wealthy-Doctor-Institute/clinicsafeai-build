"""JSON download (contract 0.4.0, decision D-33): the uploaded structure with the redacted values.

The JSON adapter makes one unit per value, "path: value". This writer walks the uploaded file in
the same order and puts each unit's redacted value back in its place. The source gives only the
shape (objects, lists, member order, duplicate keys) and the type of a value the review left
unchanged: a value or key is taken from the source only where the redacted text shows it exactly
as it was. A changed value is written as a string; a changed key as its redacted text. If the
redacted text cannot be split back into key and value, the download is refused (fail closed).
"""

from __future__ import annotations

import json

from contracts import CanonicalDocument, DocumentResult

from .json_adapter import SEPARATOR, _Object, _scalar

_REPLACED = ("auto", "removed_by_user", "added_by_user")


class _Leaf:
    __slots__ = ("keys", "path", "text", "unit")

    def __init__(self, keys: list[tuple[int, int, int, str]], path: str, text: str) -> None:
        self.keys = keys      # (object id, member index, start in path, key text) for each key on the path
        self.path = path
        self.text = text      # the value as the adapter wrote it
        self.unit = None


class _Refused(ValueError):
    pass


def _walk(value, path: str, keys: list, leaves: list, shape: dict) -> None:
    if isinstance(value, _Object):
        if not value:
            leaves.append(_Leaf(list(keys), path, "{}"))
        for index, (key, item) in enumerate(value):
            start = len(path) + (len(SEPARATOR) if path else 0)
            keys.append((id(value), index, start, key))
            _walk(item, f"{path}{SEPARATOR}{key}" if path else key, keys, leaves, shape)
            keys.pop()
    elif isinstance(value, list):
        if not value:
            leaves.append(_Leaf(list(keys), path, "[]"))
        for index, item in enumerate(value):
            _walk(item, f"{path}[{index}]", keys, leaves, shape)
    else:
        leaves.append(_Leaf(list(keys), path, _scalar(value)))
        shape[len(leaves) - 1] = value


def _mapper(findings: list):
    """Position in the original unit text -> position in the redacted text, for a position that
    is not inside a replaced item (None if it is)."""
    def where(position: int) -> int | None:
        shift = 0
        for f in findings:
            if f.start < position < f.end:
                return None
            if f.end <= position:
                shift += len(f.replacement) - (f.end - f.start)
        return position + shift
    return where


def _split(leaf: _Leaf, redacted: str, findings: list) -> tuple[dict[tuple[int, int], str], str]:
    """The redacted form of each key on the leaf's path, and the redacted value."""
    if not leaf.path:
        return {}, redacted
    where = _mapper(findings)
    keys = {}
    for obj, index, start, key in leaf.keys:
        end = start + len(key)
        a, b = where(start), where(end)
        crossing = [f for f in findings if f.start < end and f.end > start and (f.start < start or f.end > end)]
        if a is None or b is None or crossing:
            raise _Refused("an item runs across a key")
        keys[(obj, index)] = redacted[a:b]
    cut = where(len(leaf.path))
    if cut is None or redacted[cut:cut + 2] != ": ":
        raise _Refused("the key and value could not be told apart")
    return keys, redacted[cut + 2:]


def _dump(value, keys: dict, values: dict, counter, level: int) -> str:
    """Written in the walk's order, so the n-th value written is the n-th leaf."""
    pad, inner = "  " * level, "  " * (level + 1)
    if isinstance(value, _Object):
        if not value:
            return values[next(counter)]
        members = [f"{inner}{json.dumps(keys.get((id(value), i), key), ensure_ascii=False)}: "
                   f"{_dump(item, keys, values, counter, level + 1)}" for i, (key, item) in enumerate(value)]
        return "{\n" + ",\n".join(members) + "\n" + pad + "}"
    if isinstance(value, list):
        if not value:
            return values[next(counter)]
        return "[\n" + ",\n".join(inner + _dump(item, keys, values, counter, level + 1) for item in value) + "\n" + pad + "]"
    return values[next(counter)]


class JsonWriter:
    """A JSON file with the uploaded structure and the redacted values."""

    def write(self, doc: CanonicalDocument, result: DocumentResult, fmt: str = "json",
              source: bytes | None = None) -> bytes:
        if result.job_id != doc.job_id:
            raise ValueError("result does not belong to this document")
        if source is None:
            raise ValueError("a JSON download is built on the uploaded structure")
        root = json.loads(source.decode("utf-8-sig"), object_pairs_hook=_Object)
        leaves: list[_Leaf] = []
        shape: dict[int, object] = {}
        _walk(root, "", [], leaves, shape)
        units = [u for u in doc.units if not u.hidden]
        with_unit = [i for i, leaf in enumerate(leaves) if (f"{leaf.path}: {leaf.text}" if leaf.path else leaf.text).strip()]
        if len(with_unit) != len(units):
            raise _Refused("the file does not match what was checked")
        by_unit: dict[str, list] = {}
        for f in result.findings:
            if f.status in _REPLACED and f.replacement is not None:
                by_unit.setdefault(f.unit_id, []).append(f)
        keys: dict[tuple[int, int], str] = {}
        values: dict[int, str] = {}
        for i, leaf in enumerate(leaves):
            values[i] = json.dumps(shape[i], ensure_ascii=False) if i in shape else leaf.text
        for i, unit in zip(with_unit, units):
            if unit.unit_id not in result.redacted_units:
                raise ValueError("a unit has no redacted text")       # fail closed
            findings = sorted(by_unit.get(unit.unit_id, []), key=lambda f: (f.start, f.end))
            leaf_keys, value = _split(leaves[i], result.redacted_units[unit.unit_id], findings)
            for obj, index, _, original in leaves[i].keys:
                form = leaf_keys[(obj, index)]
                if form != original:                  # a key with an item in it: never the source's
                    keys.setdefault((obj, index), form)
            if value != leaves[i].text:
                values[i] = json.dumps(value, ensure_ascii=False)
        return (_dump(root, keys, values, iter(range(len(leaves))), 0) + "\n").encode("utf-8")


def read_back_json(data: bytes) -> list[tuple[None, bytes]]:
    """A written JSON file read as an upload is ("path: value" lines), for the re-scan (R5.4)."""
    from .json_adapter import JsonAdapter

    doc = JsonAdapter().read(data, "read-back")
    if doc.unsupported:
        raise ValueError("the written JSON file could not be read back")
    return [(None, "\n".join(u.text for u in doc.units).encode("utf-8"))]
