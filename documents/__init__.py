"""Document processing (Dev 2): format adapters, hidden-content inventory, export writers, and
restoring names in a file.

Adapters turn file bytes into contracts.CanonicalDocument; writers turn the redacted result into
an AI-ready file of the same type; FileRestore puts stored details back into a returned file.
Nothing here imports deid/ or app/, and nothing is written to disk.
"""

from . import _quiet  # noqa: F401  (first: the loggers that can quote a file are silenced, SEC-3)
from .csv_adapter import CsvAdapter
from .docx_adapter import DocxAdapter
from .docx_writer import DocxWriter
from .export import CsvWriter, DocumentWriter, MarkdownWriter, TextWriter, XlsxWriter, neutral_name, restored_name
from .image_adapter import ImageAdapter
from .inventory import collect_hidden, unsupported_parts
from .json_adapter import JsonAdapter
from .json_writer import JsonWriter
from .ocr import available as ocr_available
from .page_writer import PageDownloadWriter
from .pdf_adapter import PdfAdapter
from .pdf_text_writer import PdfTextWriter
from . import picture_checks  # noqa: E402  (contract 0.9.0)
from .restore import FileRestore
from .txt_adapter import TxtAdapter
from .xlsx_adapter import XlsxAdapter

__all__ = [
    "TxtAdapter", "CsvAdapter", "DocxAdapter", "PdfAdapter", "ImageAdapter", "XlsxAdapter", "JsonAdapter",
    "MarkdownWriter", "TextWriter", "CsvWriter", "XlsxWriter", "DocxWriter", "JsonWriter", "DocumentWriter",
    "PageDownloadWriter", "PdfTextWriter", "FileRestore", "neutral_name", "restored_name",
    "collect_hidden", "unsupported_parts", "ocr_available", "picture_checks",
]
