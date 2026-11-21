"""Format adapters and the export writer available to the engine service.

This is the only place where `documents/` implementations are plugged in, always as the protocols
from contracts/interfaces.py. `default_registry()` in main.py registers the four adapters and the
writer; a file type without an adapter is refused as unsupported.
"""

from __future__ import annotations

from contracts import DocumentAdapter, ExportWriter, PageWriter

EXTENSIONS = {".txt": "txt", ".md": "txt", ".csv": "csv", ".docx": "docx", ".pdf": "pdf", ".xlsx": "xlsx",
              ".json": "json", ".png": "image", ".jpg": "image", ".jpeg": "image", ".tif": "image", ".tiff": "image"}
# Download formats by source type (R5.2, decisions D-11 and D-32). "pdf" and "png" are page
# downloads (contracts.PageWriter); the first format listed is the one offered first.
EXPORT_FORMATS = {"txt": ("md", "txt"), "docx": ("md", "txt"), "pdf": ("md", "txt", "pdf"), "csv": ("csv",),
                  "xlsx": ("xlsx", "md", "txt"), "json": ("md", "txt"), "image": ("md", "txt", "png", "pdf")}
PAGE_FORMATS = ("pdf", "png")


class Registry:
    def __init__(self) -> None:
        self._adapters: dict[str, DocumentAdapter] = {}
        self.writer: ExportWriter | None = None
        self.page_writer: PageWriter | None = None
        self.ocr_available = lambda: False   # whether pictures can be read (documents.ocr_available)

    def register(self, adapter: DocumentAdapter) -> None:
        if not isinstance(adapter, DocumentAdapter) or adapter.source_type not in EXPORT_FORMATS:
            raise TypeError("adapter must implement contracts.DocumentAdapter")
        self._adapters[adapter.source_type] = adapter

    def adapter_for(self, file_name: str | None) -> DocumentAdapter | None:
        """Adapter for an uploaded file, chosen by its extension. The name is used for nothing else."""
        if not file_name or "." not in file_name:
            return None
        source_type = EXTENSIONS.get("." + file_name.rsplit(".", 1)[1].lower())
        return self._adapters.get(source_type) if source_type else None
