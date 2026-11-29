"""Document processing (Dev 2): format adapters, hidden-content inventory, export writers.

Adapters turn file bytes into contracts.CanonicalDocument; writers turn the redacted result into
an AI-ready file. Nothing here imports deid/ or app/, and nothing is written to disk.
"""

from .csv_adapter import CsvAdapter
from .docx_adapter import DocxAdapter
from .pdf_adapter import PdfAdapter
from .export import (
    CsvWriter, DocumentWriter, DocxWriter, MarkdownWriter, PdfWriter, TextWriter, XlsxWriter, neutral_name,
)
from .inventory import collect_hidden, unsupported_parts
from .txt_adapter import TxtAdapter
from .xlsx_adapter import XlsxAdapter

__all__ = [
    "TxtAdapter", "CsvAdapter", "DocxAdapter", "PdfAdapter", "XlsxAdapter",
    "MarkdownWriter", "TextWriter", "CsvWriter", "DocxWriter", "PdfWriter", "XlsxWriter", "DocumentWriter",
    "neutral_name",
    "collect_hidden", "unsupported_parts",
]
