"""Where each character of a unit's shared text sits in the source's layout (D-45).

A download that keeps the source's formatting writes the redacted text of each unit into the
layout of that unit. Every character of the redacted text gets an owner: the position of the
source character whose run (Word), cell (workbook) or place on the page (PDF) it takes. A
replacement takes the owner of the first character it replaces.

Owners come from the findings' offsets and replacements and from the length of the source text,
never from the source text itself: writers read `DocumentResult` only (documents/CLAUDE.md).
"""

from __future__ import annotations

from contracts import Finding


def applied(findings: list[Finding]) -> list[Finding]:
    """The findings that changed the text, in order, without the ones inside an earlier one: what
    the engine wrote into the shared text. A kept item shows the original text and changes nothing."""
    out, cursor = [], 0
    for f in sorted(findings, key=lambda f: (f.start, -f.end)):
        if f.status == "kept_by_user" or f.start < cursor or f.end <= f.start:
            continue
        if not f.replacement and f.status != "added_by_user":
            continue
        out.append(f)
        cursor = f.end
    return out


def owners(length: int, shared: str, findings: list[Finding]) -> list[int]:
    """One source position (0 .. length-1) per character of `shared`, the redacted text of a unit
    whose source text has `length` characters. When the findings do not account for the length of
    `shared` (the engine normalized a character), positions are spread evenly instead."""
    if length <= 0:
        return [0] * len(shared)
    out: list[int] = []
    cursor = 0
    for f in applied(findings):
        start, end = min(f.start, length), min(f.end, length)
        out.extend(range(cursor, start))
        out.extend([min(start, length - 1)] * len(f.replacement))
        cursor = max(cursor, end)
    out.extend(range(cursor, length))
    if len(out) == len(shared):
        return out
    if not shared:
        return []
    return [min(length - 1, (i * length) // len(shared)) for i in range(len(shared))]


def runs_of(shared: str, owner_list: list[int], style_of: list[int]) -> list[tuple[str, int]]:
    """`shared` cut into pieces that share one style: (text, style index), where the style of a
    character is `style_of[owner]`."""
    pieces: list[tuple[str, int]] = []
    for ch, owner in zip(shared, owner_list):
        style = style_of[owner] if 0 <= owner < len(style_of) else (style_of[-1] if style_of else 0)
        if pieces and pieces[-1][1] == style:
            pieces[-1] = (pieces[-1][0] + ch, style)
        else:
            pieces.append((ch, style))
    return pieces


def segments(length: int, shared: str, findings: list[Finding]) -> list[tuple] | None:
    """`shared` cut into what was kept and what was replaced, with the source positions each piece
    stands for: ("keep", text, start, end) where text has one character per source position, and
    ("replace", text, start, end, finding). None when the findings do not account for `shared`."""
    out: list[tuple] = []
    pos = cursor = 0
    for f in applied(findings):
        start, end = min(f.start, length), min(f.end, length)
        if start > cursor:
            out.append(("keep", shared[pos:pos + start - cursor], cursor, start))
            pos += start - cursor
        out.append(("replace", f.replacement, start, max(start, end), f))
        pos += len(f.replacement)
        cursor = max(cursor, end)
    if cursor < length:
        out.append(("keep", shared[pos:pos + length - cursor], cursor, length))
        pos += length - cursor
    return out if pos == len(shared) else None
