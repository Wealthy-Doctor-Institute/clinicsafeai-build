"""Hostile files (SEC-10, R3.7): each is refused with a reason, quickly and without using much memory, or
read without harm. Found on 2026-12-09: an 82 KB PDF whose page drawing expands to 40 MB of path
commands took 159 s and 5.3 GB to read. Synthetic data only."""
import io
import sys
import time
import zipfile
import zlib

import pytest

from documents import DocxAdapter, ImageAdapter, JsonAdapter, PdfAdapter
from tests.fixtures.synthetic import generate as g


try:
    import resource
except ImportError:                  # Windows has no getrusage: the memory bounds are checked on Linux and macOS
    resource = None


def peak_mb() -> float:
    """Peak memory of this process in MB (ru_maxrss is in kilobytes on Linux and in bytes on macOS); 0 on
    Windows, where the memory bounds below are not measured."""
    if resource is None:
        return 0.0
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 2**20 if sys.platform == "darwin" else peak / 1024


def drawing_bomb(megabytes: int = 40, in_form: bool = False) -> bytes:
    pdf = g.PdfBuilder()
    raw = zlib.compress(b"0 0 m 1 1 l S\n" * (megabytes * 1024 * 1024 // 14), 9)
    drawing = pdf.stream("/Type /XObject /Subtype /Form /BBox [0 0 612 792] /Filter /FlateDecode" if in_form
                         else "/Filter /FlateDecode", raw)
    if in_form:
        contents = pdf.stream("", "BT /F1 11 Tf 72 720 Td (Assessment: RA) Tj ET q /Fx1 Do Q")
        resources = f"/Font << /F1 {pdf.font} 0 R >> /XObject << /Fx1 {drawing} 0 R >>"
    else:
        contents, resources = drawing, f"/Font << /F1 {pdf.font} 0 R >>"
    pdf.pages.append(pdf.add(f"<< /Type /Page /Parent {pdf.pages_id} 0 R /MediaBox [0 0 612 792] "
                             f"/Contents {contents} 0 R /Resources << {resources} >> >>"))
    return pdf.build()


@pytest.mark.parametrize("in_form", [False, True], ids=["page", "form"])
def test_sec10_a_page_drawing_that_expands_far_is_refused_quickly(in_form):
    before = peak_mb()
    t0 = time.perf_counter()
    doc = PdfAdapter().read(drawing_bomb(in_form=in_form), "job-h")
    assert time.perf_counter() - t0 < 15
    assert doc.unsupported and not doc.units
    assert peak_mb() - before < 800


def test_sec10_an_ordinary_drawing_is_still_read():
    pdf = g.PdfBuilder()
    pdf.page(g.text_stream(["Assessment: seropositive RA"]) + " " + " ".join(f"{i} 0 m {i} 10 l S" for i in range(2000)))
    doc = PdfAdapter().read(pdf.build(), "job-h")
    assert not doc.unsupported and any("seropositive" in u.text for u in doc.units)


def test_sec10_entity_expansion_and_external_entities_are_refused():
    laughs = '<!ENTITY a0 "lol">' + "".join(f'<!ENTITY a{i} "{("&a" + str(i - 1) + ";") * 10}">' for i in range(1, 10))
    for prolog, body in ((f"<!DOCTYPE d [{laughs}]>", "&a9;"),
                         ('<!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>', "&x;")):
        doc = f'<?xml version="1.0"?>{prolog}<w:document {g._ROOT}><w:body><w:p><w:r><w:t>{body}</w:t></w:r></w:p></w:body></w:document>'
        read = DocxAdapter().read(g.build_docx({"word/document.xml": doc}), "job-h")
        assert read.unsupported and not any("root:" in u.text or "lollol" in u.text for u in read.units)


def test_sec10_a_zip_bomb_is_refused_without_inflating_it():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("[Content_Types].xml", g._CONTENT_TYPES)
        z.writestr("_rels/.rels", g._PACKAGE_RELS)
        with z.open(zipfile.ZipInfo("word/document.xml"), "w", force_zip64=True) as f:
            for _ in range(300):
                f.write(b" " * (1 << 20))
    before = peak_mb()
    assert DocxAdapter().read(out.getvalue(), "job-h").unsupported
    assert peak_mb() - before < 200


def test_sec10_a_picture_bomb_and_deep_json_are_refused():
    import struct
    side = 30000
    row = b"\x00" + b"\x00" * ((side + 7) // 8)
    comp = zlib.compressobj(9)
    idat = b"".join(comp.compress(row) for _ in range(side)) + comp.flush()

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", side, side, 1, 0, 0, 0, 0))
           + chunk(b"IDAT", idat) + chunk(b"IEND", b""))
    assert ImageAdapter().read(png, "job-h").unsupported
    assert JsonAdapter().read(b"[" * 100000 + b"]" * 100000, "job-h").unsupported
