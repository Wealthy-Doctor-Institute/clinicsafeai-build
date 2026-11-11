"""Plain-text adapter (R3.2). One unit per paragraph (lines up to a blank line), so a name that
wraps onto the next line stays in one unit; the characters inside a unit are exactly those of
the file, with line ends written as "\\n"."""

from __future__ import annotations

from contracts import CanonicalDocument, Locator

from ._text import decode
from .inventory import BINARY_CONTENT, UNREADABLE_ENCODING, Inventory


class TxtAdapter:
    """Implements contracts.DocumentAdapter for .txt files."""

    source_type = "txt"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        text, warnings = decode(data)
        if text is None:
            inv.block(BINARY_CONTENT if b"\x00" in data else UNREADABLE_ENCODING)
            return inv.document()
        for warning in warnings:
            inv.warn(warning)
        block: list[str] = []
        paragraph = 0
        for line in text.splitlines() + [""]:
            if line.strip():
                block.append(line)
            elif block:
                inv.add("\n".join(block), Locator("text", paragraph=paragraph))
                paragraph += 1
                block = []
        return inv.document()
