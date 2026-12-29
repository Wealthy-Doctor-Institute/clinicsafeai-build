"""A PDF that opens without a password but is encrypted, as record systems and scanners save one to keep it from being
changed (R3.5): counting its drawing commands read them still encrypted, and the file was refused as damaged. Needing a
password to open is refused as before. Synthetic data only."""
import hashlib
import struct

import pytest
from pdfminer.arcfour import Arcfour

from documents import PdfAdapter

PAD = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")
ID, PERMISSIONS = b"0123456789abcdef", -44


def rc4(key: bytes, data: bytes) -> bytes:
    return Arcfour(key).process(data)


def restricted(open_with: bytes = b"", packed: bool = False) -> bytes:
    """One page of text in a PDF with the standard 40-bit protection; `open_with` is the password to open it."""
    import zlib

    owner = rc4(hashlib.md5((b"owner" + PAD)[:32]).digest()[:5], (open_with + PAD)[:32])
    key = hashlib.md5((open_with + PAD)[:32] + owner + struct.pack("<i", PERMISSIONS) + ID).digest()[:5]
    text = b"BT /F1 12 Tf 60 700 Td (Patient: Marisol Etxeberria  MRN: 00418872) Tj ET"
    text = zlib.compress(text) if packed else text
    drawing = rc4(hashlib.md5(key + bytes([4, 0, 0, 0, 0])).digest()[:10], text)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d%s >>\nstream\n%s\nendstream" % (len(drawing), b" /Filter /FlateDecode" if packed else b"", drawing),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
               b"<< /Filter /Standard /V 1 /R 2 /P %d /O <%s> /U <%s> >>" % (PERMISSIONS, owner.hex().encode(), rc4(key, PAD).hex().encode())]
    out, places = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        places.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    table = b"".join(b"%010d 00000 n \n" % place for place in places)
    return out + (b"xref\n0 7\n0000000000 65535 f \n%strailer\n<< /Size 7 /Root 1 0 R /Encrypt 6 0 R /ID [<%s> <%s>] >>\nstartxref\n%d\n%%%%EOF"
                  % (table, ID.hex().encode(), ID.hex().encode(), len(out)))


@pytest.mark.parametrize("packed", [False, True])
def test_r3_5_a_pdf_that_opens_without_a_password_is_read(packed):
    doc = PdfAdapter().read(restricted(packed=packed), "j")
    assert doc.unsupported == [] and [u.text for u in doc.units if not u.hidden] == ["Patient: Marisol Etxeberria  MRN: 00418872"]


def test_r3_7_a_pdf_that_needs_a_password_to_open_is_refused():
    doc = PdfAdapter().read(restricted(b"secret"), "j")
    assert doc.units == [] and "password-protected" in doc.unsupported[0]
