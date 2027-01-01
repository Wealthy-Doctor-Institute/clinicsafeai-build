"""D-78: no PDF keeps the app busy without end, and a sound one reads as before (QA-031, NFR-002). Invented files only."""

import base64
import os
import random
import threading
import zlib

import pytest
from pdfminer import lzw, pdftypes

from documents import _pdf_streams as own
from documents.pdf_adapter import TOO_COMPLEX, PdfAdapter

SECONDS = 20                                                # each took minutes, hours or for ever


def pdf(objects: list[bytes]) -> bytes:
    out, places = b"%PDF-1.5\n", []
    for number, body in enumerate(objects, 1):
        places.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    table = b"".join(b"%010d 00000 n \n" % at for at in places)
    return out + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + table + \
        b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (len(objects) + 1, len(out))


def page(contents: bytes, *more: bytes, resources: bytes = b"<< >>") -> bytes:
    return pdf([b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources " + resources + b" >>", contents, *more])


def stream(data: bytes, packing: bytes, more: bytes = b"") -> bytes:
    return b"<< /Length %d /Filter /%s %s >>\nstream\n" % (len(data), packing, more) + data + b"\nendstream"


def form(number: int, draws: bytes) -> bytes:
    return stream(zlib.compress(draws), b"FlateDecode", b"/Type /XObject /Subtype /Form /BBox [0 0 9 9] /Resources << /XObject << /X%d %d 0 R >> >>"
                  % (number + 1, number + 6))


def lzw_packed(count: int) -> bytes:
    """`count` letters, the table never begun again after the first time."""
    bits, size = ["100000000"], 258
    for at in range(count):
        bits.append(format(65, f"0{9 if size < 511 else 10 if size < 1023 else 11 if size < 2047 else 12}b"))
        size += at > 0
    joined = "".join(bits)
    joined += "0" * (-len(joined) % 8)
    return int(joined, 2).to_bytes(len(joined) // 8, "big")


ENDLESS = {
    "blanks for ASCII85": page(stream(b" " * 400_000, b"ASCII85Decode")),
    "blanks around a tilde": page(stream(b" " * 200_000 + b"~" + b" " * 200_000 + b"x", b"A85")),
    "LZW without a new table": page(stream(lzw_packed(300_000), b"LZWDecode")),
    "damaged Flate": page(stream(zlib.compress(os.urandom(3_000_000))[:-9], b"FlateDecode")),
    "an object that is itself": page(b"4 0 R"),
    "objects in a circle": page(b"5 0 R", b"4 0 R"),
    "drawings that draw drawings": page(b"<< /Length 70 >>\nstream\n" + b"/X0 Do " * 10 + b"\nendstream",
                                       *(form(k, b"/X%d Do " % (k + 1) * 10) for k in range(9)), form(9, b"0 0 m S"), resources=b"<< /XObject << /X0 5 0 R >> >>"),
}


@pytest.mark.parametrize("name", ENDLESS)
def test_qa31_every_pdf_is_read_or_refused_in_time(name):
    got = []
    reading = threading.Thread(target=lambda: got.append(PdfAdapter().read(ENDLESS[name], "d")), daemon=True)
    reading.start()
    reading.join(SECONDS)
    assert got, "still busy"
    if "drawings" in name:
        assert TOO_COMPLEX in str(got[0].unsupported)


def test_qa31_a_stream_that_unpacks_to_gigabytes_is_refused_unread(monkeypatch):
    monkeypatch.setattr(own, "MAX_STREAM", 1_000_000)
    for data, packing in ((zlib.compress(b" " * 2_000_000), "FlateDecode"), (zlib.compress(b" " * 2_000_000)[:-3], "FlateDecode"), (lzw_packed(40_000), "LZWDecode")):
        with pytest.raises(own.TooMuch):
            monkeypatch.setattr(own, "MAX_STREAM", 1_000_000 if packing == "FlateDecode" else 10_000)
            pdftypes.PDFStream({"Filter": pdftypes.LIT(packing)}, data).get_data()


def test_qa31_sound_streams_read_as_the_library_reads_them():
    chance = random.Random(7)
    for _ in range(200):
        data = bytes(chance.choice(b"abc \n") for _ in range(chance.randrange(1, 9000)))
        written = base64.a85encode(data, wrapcol=chance.choice((0, 60)))
        for text in (written, b"<~" + written + b"~>", b" \n<~ " + written + b"\n~ > \r\n", written + b"~", b"~" + written + b"~>"):
            assert own.ascii85decode(text) == data
        packed = zlib.compress(data)
        assert own._inflated(packed) == own._inflated(packed + b"\r\n") == own._inflated_as_far_as_it_goes(packed) == data
        assert own._inflated_as_far_as_it_goes(packed[:-1] + b"?") == data and data.startswith(own._inflated_as_far_as_it_goes(packed[:-5]))
        with pytest.raises(zlib.error):
            own._inflated(packed[:-5])
    for count in (1, 200, 253, 254, 700, 1900, 3838, 3839, 3840, 9000):
        packed = lzw_packed(count)
        assert own.lzwdecode(packed) == lzw.lzwdecode(packed)
    for _ in range(300):                                                                 # any bytes at all: the same text, or both refuse
        noise = b"\x80" + bytes(chance.randrange(256) for _ in range(chance.randrange(1, 4000)))
        assert _or_error(own.lzwdecode, noise) == _or_error(lzw.lzwdecode, noise)


def _or_error(unpack, data: bytes):
    try:
        return unpack(data)
    except Exception:
        return "refused"
