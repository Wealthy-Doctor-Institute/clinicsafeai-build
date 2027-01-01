"""One way to read a part of a file that is XML (F-33, SEC-10): Word, Excel and the notes inside PDFs and pictures."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from xml.parsers import expat


class UnreadableXml(ValueError):
    """The part is no XML this app reads, or it brings a document type of its own (entities that grow without end)."""


class _RootReached(Exception):
    pass


def _refuse(*_) -> None:
    raise UnreadableXml


def _reached(*_) -> None:
    raise _RootReached


def parse(data: bytes) -> ET.Element:
    """
    The root element of an XML part.

    A document type stands before the first element, so the parser itself is asked for one up to there. Looking for the
    letters "<!DOCTYPE" missed a part written in UTF-16 and a declaration after a long comment.

    Args:
        data (bytes): The part, in any encoding the parser knows.

    Raises:
        UnreadableXml: It has a document type, is not well formed, or its encoding is not read.
    """
    ahead = expat.ParserCreate()
    ahead.StartDoctypeDeclHandler, ahead.StartElementHandler = _refuse, _reached
    try:
        try:
            ahead.Parse(data, True)
        except _RootReached:
            pass
        return ET.fromstring(data)
    except (ET.ParseError, expat.ExpatError, LookupError, ValueError) as exc:       # ValueError: an encoding of several bytes
        raise UnreadableXml from exc
