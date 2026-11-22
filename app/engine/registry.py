"""Format adapters and the export writer available to the engine service.

This is the only place where `documents/` implementations are plugged in, always as the protocols
from contracts/interfaces.py. `default_registry()` in main.py registers the adapters, the writers and
the file restorer; a file type without an adapter is refused as unsupported.
"""

from __future__ import annotations

from contracts import DocumentAdapter, ExportWriter, FileRestorer, PageWriter

# The kind of file, from its extension only (the name is used for nothing else): it picks the
# adapter and the download offered first, which is always the same type as the upload (D-33).
KINDS = {".txt": "txt", ".md": "md", ".csv": "csv", ".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx",
         ".json": "json", ".png": "png", ".jpg": "jpg", ".jpeg": "jpg", ".tif": "tiff", ".tiff": "tiff"}
SOURCE_TYPES = {"txt": "txt", "md": "txt", "csv": "csv", "docx": "docx", "pdf": "pdf", "xlsx": "xlsx",
                "json": "json", "png": "image", "jpg": "image", "tiff": "image"}
EXTENSIONS = {ext: SOURCE_TYPES[kind] for ext, kind in KINDS.items()}
# Download formats by kind of file (R5.2, decisions D-11, D-32, D-33): the first is the file's own
# type. "pdf", "png", "jpg" and "tiff" are page downloads (contracts.PageWriter).
FORMATS_BY_KIND = {"txt": ("txt", "md"), "md": ("md", "txt"), "csv": ("csv",), "xlsx": ("xlsx", "md", "txt"),
                   "docx": ("docx", "md", "txt"), "json": ("json", "md", "txt"), "pdf": ("pdf", "md", "txt"),
                   "png": ("png", "pdf", "md", "txt"), "jpg": ("jpg", "pdf", "png", "md", "txt"),
                   "tiff": ("tiff", "pdf", "png", "md", "txt")}
EXPORT_FORMATS = {}                                   # every format a source type can have
for _kind, _formats in FORMATS_BY_KIND.items():
    EXPORT_FORMATS[SOURCE_TYPES[_kind]] = tuple(dict.fromkeys(EXPORT_FORMATS.get(SOURCE_TYPES[_kind], ()) + _formats))
PAGE_FORMATS = ("pdf", "png", "jpg", "tiff")
SINGLE_PAGE_FORMATS = ("png", "jpg")


def kind_of(file_name: str | None) -> str | None:
    if not file_name or "." not in file_name:
        return None
    return KINDS.get("." + file_name.rsplit(".", 1)[1].lower())


class Registry:
    def __init__(self) -> None:
        self._adapters: dict[str, DocumentAdapter] = {}
        self.writer: ExportWriter | None = None
        self.page_writer: PageWriter | None = None
        self.restorer: FileRestorer | None = None    # Restore names in a file (contract 0.4.0)
        self.ocr_available = lambda: False   # whether pictures can be read (documents.ocr_available)

    def register(self, adapter: DocumentAdapter) -> None:
        if not isinstance(adapter, DocumentAdapter) or adapter.source_type not in EXPORT_FORMATS:
            raise TypeError("adapter must implement contracts.DocumentAdapter")
        self._adapters[adapter.source_type] = adapter

    def adapter_for(self, file_name: str | None) -> DocumentAdapter | None:
        """Adapter for an uploaded file, chosen by its extension. The name is used for nothing else."""
        kind = kind_of(file_name)
        return self._adapters.get(SOURCE_TYPES[kind]) if kind else None
