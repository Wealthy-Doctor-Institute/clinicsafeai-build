"""Word (.docx) adapter (R3.4, R3.6, R3.7).

Reads the package with the standard library only (zipfile and ElementTree), in memory. Visible
text (body, tables, headers, footers, footnotes, endnotes, text boxes) becomes visible units.
Everything else that holds text becomes a hidden unit: comments, text removed by tracked
changes, file properties, author names, field codes, picture descriptions, content-control
lists, links to outside files, and any other XML part. Text in pictures is read with OCR and
becomes visible "picture" units (D-32); a picture that cannot be read gets a warning. Parts that
cannot be read (embedded objects, macros, unknown parts) are listed as unsupported, which blocks
release.

Elements are matched by local name, so the transitional and strict namespaces, DrawingML
paragraphs and math text are all handled by the same code.
"""

from __future__ import annotations

import io
import re
import zipfile
import zlib
from xml.etree import ElementTree as ET

from contracts import CanonicalDocument, Locator

from ._names import APP_NO_TEXT
from ._symbols import shown, symbol
from .image_adapter import READABLE_PICTURES, read_embedded_picture
from .inventory import (
    IMAGES_NOT_INCLUDED, PICTURE_WORDS_UNCLEAR, TOO_LARGE, UNKNOWN_PART, UNREADABLE_FILE, Inventory,
    classify_docx_part, unsupported_parts,
)

MAX_PARTS = 2000
MAX_PART_BYTES = 64 * 1024 * 1024
MAX_TOTAL_BYTES = 256 * 1024 * 1024

_PERSON_FIELDS = {"creator", "lastModifiedBy", "Manager"}
_DATE_FIELDS = {"created", "modified", "lastPrinted"}
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T")


class _Unreadable(Exception):
    """A part that cannot be parsed safely."""


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _attr(element: ET.Element, name: str) -> str | None:
    for key, value in element.attrib.items():
        if _local(key) == name:
            return value
    return None


def _parse(data: bytes) -> ET.Element:
    """Parse one XML part. Document type declarations are refused (entity expansion)."""
    probe = data
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        probe = data.decode("utf-16", "ignore").encode("utf-8")
    if b"<!DOCTYPE" in probe.upper() or b"<!ENTITY" in probe.upper():
        raise _Unreadable
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise _Unreadable from exc


def run_font(run: ET.Element) -> str | None:
    """The font a run of text names for itself."""
    fonts = next((f for props in run if _local(props.tag) == "rPr" for f in props if _local(f.tag) == "rFonts"), None)
    return None if fonts is None else _attr(fonts, "ascii") or _attr(fonts, "hAnsi")


def _find(element: ET.Element, target: str, stop: tuple[str, ...]):
    """Descendants named `target`, in order, without entering `stop` elements or other targets."""
    for child in element:
        name = _local(child.tag)
        if name == target:
            yield child
        elif name not in stop:
            yield from _find(child, target, stop)


class _Paragraph:
    def __init__(self) -> None:
        self.current: list[str] = []       # text as the document reads now
        self.previous: list[str] = []      # text before the tracked changes
        self.has_deleted = False
        self.hidden: list[tuple[str, str]] = []   # (part, text): field codes, descriptions, bookmarks
        self.boxes: list[ET.Element] = []         # text boxes anchored in this paragraph

    def text(self, value: str, deleted: bool, inserted: bool) -> None:
        if deleted:
            self.previous.append(value)
            self.has_deleted = self.has_deleted or bool(value.strip())
        else:
            self.current.append(value)
            if not inserted:
                self.previous.append(value)


class _Story:
    """One stream of text: the body, a header, the comments."""

    def __init__(self, part: str, hidden: bool) -> None:
        self.part = part
        self.hidden = hidden
        self.paragraphs = 0
        self.tables = 0


class _Reader:
    def __init__(self, inv: Inventory) -> None:
        self.inv = inv
        self.people: dict[tuple[str, str, str | None], None] = {}   # (field, value, category), in order

    # -- names and dates on comments and tracked changes --------------------------------------
    def note_people(self, element: ET.Element) -> None:
        kind = "comment" if _local(element.tag) == "comment" else "revision"
        author, initials, date = _attr(element, "author"), _attr(element, "initials"), _attr(element, "date")
        if author:
            self.people[(f"{kind}_author", author, "PERSON")] = None
        if initials:
            self.people[(f"{kind}_initials", initials, "PERSON")] = None
        if date:
            self.people[(f"{kind}_date", date[:10], "DATE")] = None

    def note_properties(self, element: ET.Element) -> None:
        for item in element.iter():
            self.note_people(item)

    def control_properties(self, element: ET.Element, story: _Story) -> None:
        """Content control: its title, tag and list choices are text the reader does not see."""
        for item in element.iter():
            name = _local(item.tag)
            values = []
            if name in ("alias", "tag"):
                values = [_attr(item, "val")]
            elif name == "listItem":
                values = [_attr(item, "displayText"), _attr(item, "value")]
            for value in dict.fromkeys(v for v in values if v and v.strip()):
                self.inv.add(value.strip(), Locator("docx_part", part="content_control"), True)
        self.note_properties(element)

    # -- block level ------------------------------------------------------------------------
    def blocks(self, element: ET.Element, story: _Story, cell: tuple[int, int, int] | None = None) -> None:
        for child in element:
            name = _local(child.tag)
            if name == "p":
                self.paragraph(child, story, cell)
            elif name == "tbl":
                table = story.tables
                story.tables += 1
                self.note_people(child)
                for r, row in enumerate(_find(child, "tr", ("tbl", "tblPr", "tblGrid"))):
                    for c, tc in enumerate(_find(row, "tc", ("tbl", "trPr", "tblPrEx"))):
                        self.blocks(tc, story, (table, r, c))
                for properties in _find(child, "trPr", ("tbl", "tc")):
                    self.note_properties(properties)
            elif name == "sdtPr":
                self.control_properties(child, story)
            elif name == "AlternateContent":
                for branch in self.branches(child):
                    self.blocks(branch, story, cell)
            elif name.endswith("Pr") or name == "tblGrid":
                self.note_properties(child)
            else:
                self.note_people(child)
                self.blocks(child, story, cell)

    @staticmethod
    def branches(alternate: ET.Element) -> list[ET.Element]:
        """The preferred branch of an AlternateContent; the fallback repeats the same content."""
        choices = [c for c in alternate if _local(c.tag) == "Choice"]
        return choices[:1] or [c for c in alternate if _local(c.tag) == "Fallback"]

    def paragraph(self, element: ET.Element, story: _Story, cell: tuple[int, int, int] | None) -> None:
        para = _Paragraph()
        self.note_people(element)
        self.inline(element, para, story, False, False)
        index = story.paragraphs
        story.paragraphs += 1
        table, row, col = cell if cell else (None, None, None)
        current, previous = "".join(para.current).strip(), "".join(para.previous).strip()
        if current:
            self.inv.add(current, Locator("docx_part", part=story.part, paragraph=index, table=table, row=row, col=col),
                         story.hidden)
        if para.has_deleted and previous and previous != current:
            self.inv.add(previous, Locator("docx_part", part="tracked_delete", paragraph=index, table=table,
                                           row=row, col=col), True)
        for part, text in para.hidden:
            self.inv.add(text, Locator("docx_part", part=part, paragraph=index), True)
        for box in para.boxes:
            self.blocks(box, story, cell)

    # -- inside a paragraph -------------------------------------------------------------------
    def inline(self, element: ET.Element, para: _Paragraph, story: _Story, deleted: bool, inserted: bool) -> None:
        for child in element:
            name = _local(child.tag)
            if name == "t":
                para.text(shown(child.text or "", run_font(element)), deleted, inserted)
            elif name == "sym":
                para.text(symbol(_attr(child, "font"), _attr(child, "char")), deleted, inserted)
            elif name == "delText":
                para.text(child.text or "", True, inserted)
            elif name in ("instrText", "delInstrText"):
                if child.text and child.text.strip():
                    para.hidden.append(("field_code", child.text.strip()))
            elif name in ("tab", "ptab"):
                para.text("\t", deleted, inserted)
            elif name in ("br", "cr"):
                para.text("\n", deleted, inserted)
            elif name == "noBreakHyphen":
                para.text("-", deleted, inserted)
            elif name in ("del", "moveFrom"):
                self.note_people(child)
                self.inline(child, para, story, True, inserted)
            elif name in ("ins", "moveTo"):
                self.note_people(child)
                self.inline(child, para, story, deleted, True)
            elif name == "txbxContent":
                para.boxes.append(child)
            elif name == "AlternateContent":
                for branch in self.branches(child):
                    self.inline(branch, para, story, deleted, inserted)
            elif name in ("docPr", "cNvPr"):
                for key in ("descr", "title", "name"):
                    value = _attr(child, key)
                    if value and value.strip() and ("alt_text", value.strip()) not in para.hidden:
                        para.hidden.append(("alt_text", value.strip()))
            elif name == "sdtPr":
                self.control_properties(child, story)
            elif name.endswith("Pr"):
                self.note_properties(child)
            else:
                if name == "fldSimple":
                    code = _attr(child, "instr")
                    if code and code.strip():
                        para.hidden.append(("field_code", code.strip()))
                elif name == "bookmarkStart":
                    label = _attr(child, "name")
                    if label and not label.startswith("_"):
                        para.hidden.append(("bookmark", label))
                description = _attr(child, "alt")
                if description and description.strip():
                    para.hidden.append(("alt_text", description.strip()))
                self.note_people(child)
                self.inline(child, para, story, deleted, inserted)

    # -- parts other than text streams --------------------------------------------------------
    def sweep(self, element: ET.Element, story: _Story) -> None:
        """Any other XML part: every paragraph and every loose piece of text, as hidden units."""
        for child in element:
            if _local(child.tag) == "p":
                self.paragraph(child, story, None)
            else:
                if child.text and child.text.strip():
                    self.inv.add(child.text.strip(), Locator("docx_part", part=story.part), True)
                self.sweep(child, story)
            if child.tail and child.tail.strip():
                self.inv.add(child.tail.strip(), Locator("docx_part", part=story.part), True)

    def properties(self, root: ET.Element, lower_name: str) -> None:
        if lower_name == "docprops/custom.xml":
            for prop in root:
                self.inv.metadata("custom_property_name", _attr(prop, "name") or "")
                for piece in prop.itertext():
                    self.inv.metadata("custom_property", piece)
            return
        for field in root:
            name = _local(field.tag)
            if name in APP_NO_TEXT:
                continue
            category = "PERSON" if name in _PERSON_FIELDS else "ORGANIZATION" if name == "Company" else None
            for piece in field.itertext():
                if name in _DATE_FIELDS:
                    self.inv.metadata(name, piece.strip()[:10] if _TIMESTAMP.match(piece.strip()) else piece, "DATE")
                else:
                    self.inv.metadata(name, piece, category)

    def settings(self, root: ET.Element) -> None:
        for item in root.iter():
            name = _local(item.tag)
            if name == "docVar":
                for key in ("name", "val"):
                    self.inv.metadata("document_variable", _attr(item, key) or "")
            elif name == "mailMerge":
                for inner in item.iter():
                    self.inv.metadata("mail_merge", _attr(inner, "val") or "")
            self.note_people(item)

    def people_part(self, root: ET.Element) -> None:
        for person in root.iter():
            self.inv.metadata("revision_author", _attr(person, "author") or "", "PERSON")
            self.inv.metadata("account", _attr(person, "userId") or "", "USERNAME")

    def relationships(self, root: ET.Element, seen: set[str]) -> None:
        for relation in root:
            target = (_attr(relation, "Target") or "").strip()
            if (_attr(relation, "TargetMode") or "").lower() == "external" and target and target not in seen:
                seen.add(target)
                self.inv.add(target, Locator("docx_part", part="external_link"), True, "URL")


class DocxAdapter:
    """Implements contracts.DocumentAdapter for .docx files."""

    source_type = "docx"

    def read(self, data: bytes, job_id: str) -> CanonicalDocument:
        inv = Inventory(job_id, self.source_type, data)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as package:
                self._read(package, inv)
        except (zipfile.BadZipFile, zipfile.LargeZipFile, NotImplementedError, RuntimeError, EOFError, OSError,
                zlib.error):
            inv.units.clear()
            inv.block(UNREADABLE_FILE)
        return inv.document()

    def _read(self, package: zipfile.ZipFile, inv: Inventory) -> None:
        infos = [info for info in package.infolist() if not info.is_dir()]
        names = {info.filename.lower(): info for info in infos}
        if "word/document.xml" not in names or any(info.flag_bits & 0x1 for info in infos):
            inv.block(UNREADABLE_FILE)
            return
        if (len(infos) > MAX_PARTS or sum(info.file_size for info in infos) > MAX_TOTAL_BYTES
                or any(info.file_size > MAX_PART_BYTES for info in infos)):
            inv.block(TOO_LARGE)
            return
        if len(names) != len(infos):                      # two parts with one name: not a valid package
            inv.block(UNKNOWN_PART)
        for description in unsupported_parts(list(names)):
            inv.block(description)

        def root_of(lower_name: str) -> ET.Element | None:
            with package.open(names[lower_name]) as stream:
                raw = stream.read(MAX_PART_BYTES + 1)
            if len(raw) > MAX_PART_BYTES:
                inv.block(TOO_LARGE)
                return None
            try:
                return _parse(raw)
            except _Unreadable:
                inv.block(UNKNOWN_PART)
                return None

        reader = _Reader(inv)
        kinds = {name: classify_docx_part(name) for name in names}
        read = [name for name, kind in kinds.items() if kind == "read"]
        headers = sorted(n for n in read if n.startswith("word/header"))
        footers = sorted(n for n in read if n.startswith("word/footer"))
        streams = [(n, f"header{i + 1}", False) for i, n in enumerate(headers)]
        streams.append(("word/document.xml", "body", False))
        streams += [(n, n[5:-4], False) for n in ("word/footnotes.xml", "word/endnotes.xml") if n in names]
        streams += [(n, f"footer{i + 1}", False) for i, n in enumerate(footers)]
        if "word/comments.xml" in names:
            streams.append(("word/comments.xml", "comments", True))
        for name, part, hidden in streams:
            root = root_of(name)
            if root is not None:
                reader.blocks(root, _Story(part, hidden))

        for name in ("docprops/core.xml", "docprops/app.xml", "docprops/custom.xml"):
            root = root_of(name) if name in names else None
            if root is not None:
                reader.properties(root, name)
        root = root_of("word/settings.xml") if "word/settings.xml" in names else None
        if root is not None:
            reader.settings(root)
        root = root_of("word/people.xml") if "word/people.xml" in names else None
        if root is not None:
            reader.people_part(root)
        for field, value, category in reader.people:
            inv.metadata(field, value, category)

        seen: set[str] = set()
        for name in sorted(n for n, kind in kinds.items() if kind == "relationships"):
            root = root_of(name)
            if root is not None:
                reader.relationships(root, seen)
        for name in sorted(n for n, kind in kinds.items() if kind == "sweep"):
            root = root_of(name)
            if root is not None:
                reader.sweep(root, _Story("other", True))
        self._pictures(package, names, kinds, inv)

    @staticmethod
    def _pictures(package: zipfile.ZipFile, names: dict, kinds: dict, inv: Inventory) -> None:
        """Text in pictures is read with OCR and checked like the rest of the file (D-32); the
        pictures themselves are never in a text download. A picture that cannot be read (a
        drawing format such as EMF, or no OCR installed) gets the warning instead."""
        outcomes = []
        for index, name in enumerate(sorted(n for n, kind in kinds.items() if kind == "image")):
            if not name.endswith(READABLE_PICTURES):
                outcomes.append("unread")
                continue
            with package.open(names[name]) as stream:
                data = stream.read(MAX_PART_BYTES + 1)
            outcomes.append(read_embedded_picture(data, inv, Locator("picture", part="picture", paragraph=index)))
        if "unread" in outcomes:
            inv.warn(IMAGES_NOT_INCLUDED)
        if "unclear" in outcomes:
            inv.warn(PICTURE_WORDS_UNCLEAR)
