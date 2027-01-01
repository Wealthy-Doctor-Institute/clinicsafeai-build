"""XML inside a file is read safely in whatever encoding it is written (F-33, SEC-10)."""

from __future__ import annotations

import pytest

from documents import _xml, docx_adapter, xlsx_adapter

BOMB = '<?xml version="1.0"{}?><!DOCTYPE a [<!ENTITY b "bbbb">]><a>&b;</a>'
REFUSED = {
    "UTF-8": BOMB.format("").encode(),
    "UTF-16 with its mark": BOMB.format(' encoding="UTF-16"').encode("utf-16"),
    "UTF-16 LE without": BOMB.format(' encoding="UTF-16LE"').encode("utf-16-le"),
    "UTF-16 BE without": BOMB.format(' encoding="UTF-16BE"').encode("utf-16-be"),
    "after a long comment": b"<!--" + b"x" * 9000 + b"--><!DOCTYPE a><a/>",
    "an encoding of several bytes": b'<?xml version="1.0" encoding="shift_jis"?><a/>',
    "an unknown encoding": b'<?xml version="1.0" encoding="nothing"?><a/>',
    "not well formed": b"<a><b></a>",
    "nothing": b"",
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_f33_a_part_with_a_document_type_or_an_unknown_encoding_is_refused_and_nothing_else_is_raised(name):
    with pytest.raises(_xml.UnreadableXml):
        _xml.parse(REFUSED[name])
    for reader in (docx_adapter, xlsx_adapter):
        with pytest.raises(reader._Unreadable):
            reader._parse(REFUSED[name])


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16", "iso-8859-1"])
def test_f33_ordinary_parts_are_read_and_may_speak_of_a_doctype(encoding):
    declared = encoding.replace("-sig", "")
    data = f'<?xml version="1.0" encoding="{declared}"?><a>José &lt;!DOCTYPE html&gt;</a>'.encode(encoding)
    assert _xml.parse(data).text == "José <!DOCTYPE html>"
