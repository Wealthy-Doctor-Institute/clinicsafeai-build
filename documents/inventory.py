"""Inventory of everything found in a file: units, hidden content, unsupported parts (R3.6, R3.7).

Every adapter builds its CanonicalDocument through `Inventory`, so the rules are the same for all
formats: every piece of text becomes a unit, visible or hidden; anything that cannot be read is
listed in `unsupported` as a description without content, which blocks release; skipping silently
is a defect.
"""

from __future__ import annotations

import hashlib

from contracts import CATEGORIES, CanonicalDocument, ContentUnit, Locator, Page

from ._text import same_breaks

# Descriptions never quote file content or part names taken from the file.
UNREADABLE_FILE = "This file could not be opened. It may be damaged or password-protected."
UNREADABLE_ENCODING = ("The letters of this file could not be read for certain. Open it in the program it comes from, save it as UTF-8 "
                       "(in Excel: \"CSV UTF-8\"), and add it again.")
BINARY_CONTENT = "This file contains data that is not text."
TOO_LARGE = "This file is too large to check."


class Inventory:
    """Collects the units, unsupported entries and warnings of one file."""

    def __init__(self, job_id: str, source_type: str, data: bytes):
        self.job_id = job_id
        self.source_type = source_type
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.units: list[ContentUnit] = []
        self.unsupported: list[str] = []
        self.warnings: list[str] = []
        self.pages: list[Page] = []

    def add(self, text: str, locator: Locator, hidden: bool = False, category: str | None = None,
            char_boxes: tuple | None = None) -> None:
        """Add one unit. `category` marks a unit whose whole text is one known identifier (a CSV
        cell in a known column, an author name in file properties). `char_boxes`: one box per
        character, for units on a page (contract 0.3.0). Every line break is a "\\n", whatever the file has (D-65)."""
        if category is not None and category not in CATEGORIES:
            raise ValueError(f"unknown category {category!r}")
        hidden = hidden or locator.kind == "metadata"
        self.units.append(ContentUnit(f"u{len(self.units):06d}", same_breaks(text), locator, hidden, category, char_boxes))

    def metadata(self, field: str, text: str, category: str | None = None) -> None:
        if text and text.strip():
            self.add(text.strip(), Locator("metadata", field=field), True, category)

    def block(self, description: str) -> None:
        if description not in self.unsupported:
            self.unsupported.append(description)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def document(self) -> CanonicalDocument:
        doc = CanonicalDocument(self.job_id, self.source_type, self.sha256, self.units,
                                self.unsupported, self.warnings, self.pages)
        problems = doc.validate()
        if problems:
            raise ValueError(f"adapter produced an invalid document: {problems}")
        return doc


def collect_hidden(doc: CanonicalDocument) -> list[ContentUnit]:
    """Units that are not body text (properties, comments, tracked deletions, field codes), for the
    "Hidden content" section of the review screen (R3.6)."""
    return [unit for unit in doc.units if unit.hidden]


# -- Word (.docx) package parts ------------------------------------------------------------------
# Parts read in full by documents/docx_adapter.py.
_DOCX_READ = ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml", "word/comments.xml",
              "word/settings.xml", "word/people.xml", "docprops/core.xml", "docprops/app.xml", "docprops/custom.xml")
_DOCX_READ_PREFIXES = ("word/header", "word/footer")
# Formatting and packaging parts that hold no document text.
_DOCX_NO_TEXT = ("[content_types].xml", "word/styles.xml", "word/styleswitheffects.xml",
                 "word/fonttable.xml", "word/numbering.xml", "word/websettings.xml",
                 "word/commentsextended.xml", "word/commentsids.xml", "word/commentsextensible.xml",
                 "docprops/thumbnail.jpeg", "docprops/thumbnail.emf", "docprops/thumbnail.wmf")
_DOCX_NO_TEXT_PREFIXES = ("word/theme/", "word/fonts/", "customxml/itemprops")
# Other XML parts are swept for any text they hold; the text becomes hidden units.
_DOCX_SWEEP_PREFIXES = ("customxml/item", "docmetadata/", "docprops/", "word/")
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".emf", ".wmf", ".svg", ".wdp")

IMAGES_NOT_INCLUDED = ("This file contains pictures that could not be read. They are not checked and are not "
                       "included in the download.")
PICTURE_WORDS_UNCLEAR = ("Some words in the pictures of this file could not be read clearly. They are left out of "
                         "the download.")
CHARTS_NOT_INCLUDED = ("This file contains charts. They are not included in the download. Their words are listed under "
                       "Hidden content.")
RESULTS_NOT_SAVED = ("Some cells of this file have a formula but no saved result, so they are empty here and in the "
                     "download. Open the file in Excel, save it, then add it again.")
NEEDS_OCR = ("This picture needs the text recognition component, which is not installed on this computer, "
             "to be read.")


def _pages(numbers: list[int]) -> str:
    numbers = sorted(set(numbers))
    if len(numbers) == 1:
        return f"Page {numbers[0]}"
    return "Pages " + ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"


def pictures_without_text(numbers: list[int]) -> str:
    """Pictures with no readable text (photos, signatures, handwriting) on these pages."""
    verb = "has" if len(set(numbers)) == 1 else "have"
    return (f"{_pages(numbers)} {verb} pictures with no readable text, such as a photo, a signature or "
            "handwriting. They are not in a text download and are painted over in a PDF download.")


def pictures_not_read_clearly(numbers: list[int]) -> str:
    """Words in pictures that could not be read clearly on these pages: left out of every download."""
    return (f"Some words in pictures on {_pages(numbers).lower()} could not be read clearly. They are left "
            "out of the download; please compare the version to share with the page.")
EMBEDDED_OBJECT = "This file contains an embedded object (for example a spreadsheet or another file) that could not be read."
MACROS = "This file contains macros, which could not be read."
UNKNOWN_PART = "A part of this file could not be read."


def classify_docx_part(name: str) -> str:
    """How a part of a .docx package is handled: "read", "relationships", "no_text", "image",
    "sweep" (all text extracted as hidden units) or "unsupported"."""
    lower = name.lower()
    if lower.endswith("/"):
        return "no_text"
    if lower.endswith(".rels"):
        return "relationships"
    if lower in _DOCX_READ or (lower.startswith(_DOCX_READ_PREFIXES) and lower.endswith(".xml")):
        return "read"
    if lower in _DOCX_NO_TEXT or lower.startswith(_DOCX_NO_TEXT_PREFIXES):
        return "no_text"
    if lower.startswith("word/media/") and lower.endswith(_IMAGE_SUFFIXES):
        return "image"
    if lower.endswith(".xml") and lower.startswith(_DOCX_SWEEP_PREFIXES):
        return "sweep"
    return "unsupported"


def unsupported_parts(part_names: list[str]) -> list[str]:
    """Descriptions of the parts of a .docx package that cannot be read (R3.7). No part names are
    quoted: they come from the file."""
    found: list[str] = []
    for name in part_names:
        if classify_docx_part(name) != "unsupported":
            continue
        lower = name.lower()
        if "vbaproject" in lower or "vbadata" in lower:
            description = MACROS
        elif lower.startswith("word/embeddings/") or lower.endswith((".bin", ".xlsx", ".docx", ".pptx", ".pdf")):
            description = EMBEDDED_OBJECT
        else:
            description = UNKNOWN_PART
        if description not in found:
            found.append(description)
    return found
