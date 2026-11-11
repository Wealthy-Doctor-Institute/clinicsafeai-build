"""Format adapters and the export writer available to the engine service.

This is the only place where `documents/` implementations are plugged in, always as the protocols
from contracts/interfaces.py. Until M2 lands the adapters, the default registry is empty and every
upload is refused as an unsupported file type.
"""

from __future__ import annotations

from contracts import DocumentAdapter, ExportWriter

EXTENSIONS = {".txt": "txt", ".csv": "csv", ".docx": "docx", ".pdf": "pdf"}
# Download formats by source type (R5.2, decision D-11).
EXPORT_FORMATS = {"txt": ("md", "txt"), "docx": ("md", "txt"), "pdf": ("md", "txt"), "csv": ("csv",)}


class Registry:
    def __init__(self) -> None:
        self._adapters: dict[str, DocumentAdapter] = {}
        self.writer: ExportWriter | None = None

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
