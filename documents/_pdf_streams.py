"""What pdfminer.six does without end, done with one (QA-031, D-78). A damaged or hostile PDF of a few kilobytes kept it busy for hours:
blanks where ASCII85 text should be, a Flate or LZW stream that is damaged or never starts its table again, an object that refers to
itself, drawings that draw drawings. There is no release of the library without these (20260107 is the newest). Importing this module
puts the functions below in their place; for a sound file they give what the library's own give (tests/documents/test_endless_pdf.py).
"""

from __future__ import annotations

import zlib
from base64 import a85decode

from pdfminer import pdftypes
from pdfminer.pdfinterp import PDFPageInterpreter

MAX_STREAM = 256 * 1024 * 1024         # what one stream may unpack to: more than a page scanned in colour at 600 dpi
MAX_DRAWN = 50_000                     # drawings and pictures drawn on one page, counted each time
_CHUNK = 64 * 1024
_BLANKS = b" \t\n\r\x0b\x0c"


class TooMuch(Exception):
    """A stream unpacks to more, or a page draws more, than any real document does."""


def ascii85decode(data: bytes) -> bytes:
    """ASCII85 text, with or without its "<~" and "~>"."""
    data = data.strip(_BLANKS)
    begun = data[1:].lstrip(_BLANKS) if data[:1] == b"<" else data
    if begun[:1] == b"~":
        data = begun[1:].lstrip(_BLANKS)
    ended = data[:-1].rstrip(_BLANKS) if data[-1:] == b">" else data
    if ended[-1:] == b"~":
        data = ended[:-1].rstrip(_BLANKS)
    return a85decode(data)


def lzwdecode(data: bytes) -> bytes:
    """LZW as PDF writes it. Codes have at most 12 bits, so the table ends at 4,096 entries; what cannot be read ends the text."""
    out, size = [], 0
    table: list[bytes] = []
    last, bits, held, width = b"", 0, 0, 9
    for byte in data:
        bits, held = (bits << 8) | byte, held + 8
        if held < width:
            continue
        held -= width
        code, bits = bits >> held, bits & ((1 << held) - 1)
        if code == 256:
            table, last, width = [bytes((c,)) for c in range(256)] + [b"", b""], b"", 9
            continue
        if code == 257:
            continue
        if not last:
            if code >= len(table):
                raise ValueError("an LZW stream that begins without a table")
            piece = table[code]
        elif code < len(table):
            piece = table[code]
            if len(table) < 4096:
                table.append(last + piece[:1])
        elif code == len(table) < 4096:
            piece = last + last[:1]
            table.append(piece)
        else:
            break
        width = 9 if len(table) < 511 else 10 if len(table) < 1023 else 11 if len(table) < 2047 else 12
        last = piece
        out.append(piece)
        size += len(piece)
        if size > MAX_STREAM:
            raise TooMuch
    return b"".join(out)


def _inflated(data: bytes) -> bytes:
    """zlib.decompress with a limit. Raises zlib.error for a stream that is damaged or cut off, as it does."""
    flate = zlib.decompressobj()
    out = flate.decompress(data, MAX_STREAM + 1)
    if len(out) > MAX_STREAM:
        raise TooMuch
    if not flate.eof:
        raise zlib.error("incomplete or truncated stream")
    return out


def _inflated_as_far_as_it_goes(data: bytes) -> bytes:
    """A stream cut off at its end, or with a wrong checksum there. Damage before that raises zlib.error."""
    flate, out, size = zlib.decompressobj(), [], 0
    for start in range(0, len(data), _CHUNK):
        before = flate.copy()
        try:
            piece = flate.decompress(data[start:start + _CHUNK], MAX_STREAM + 1)
        except zlib.error:
            piece = _last_bytes(before, data, start)
            out.append(piece)
            break
        out.append(piece)
        size += len(piece)
        if size > MAX_STREAM:
            raise TooMuch
    return b"".join(out)


def _last_bytes(flate, data: bytes, start: int) -> bytes:
    """The piece in which a stream breaks off, byte by byte: fine when only the checksum after the data is wrong."""
    out = []
    for at in range(start, min(start + _CHUNK, len(data))):
        try:
            out.append(flate.decompress(data[at:at + 1]))
        except zlib.error:
            if at < len(data) - 3:
                raise
            break
    return b"".join(out)


class _Zlib:
    """`zlib` as pdfminer.pdftypes uses it, with a limit."""

    error = zlib.error
    decompressobj = staticmethod(zlib.decompressobj)
    decompress = staticmethod(_inflated)


_one_step = pdftypes.PDFObjRef.resolve


def _resolve(self, default: object = None):
    """What a reference stands for, followed to its end. References that go in a circle stand for nothing."""
    seen: set[int] = set()
    found: object = self
    while isinstance(found, pdftypes.PDFObjRef):
        if found.objid in seen:
            return default
        seen.add(found.objid)
        found = _one_step(found, default)
    return found


class PageDrawing(PDFPageInterpreter):
    """Draws a page. A few drawings that draw each other ten times over are ten thousand million drawings: that is given up."""

    def process_page(self, page) -> None:
        self.device.drawn = 0
        super().process_page(page)

    def do_Do(self, name) -> None:
        self.device.drawn = getattr(self.device, "drawn", 0) + 1
        if self.device.drawn > MAX_DRAWN:
            raise TooMuch
        super().do_Do(name)


pdftypes.ascii85decode, pdftypes.lzwdecode = ascii85decode, lzwdecode
pdftypes.zlib, pdftypes.decompress_corrupted = _Zlib, _inflated_as_far_as_it_goes
pdftypes.PDFObjRef.resolve = _resolve
