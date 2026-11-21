"""Document processing (Dev 2): format adapters, hidden-content inventory, export writers.

Adapters turn file bytes into contracts.CanonicalDocument; writers turn the redacted result into
an AI-ready file. Nothing here imports deid/ or app/, and nothing is written to disk.
"""

from .csv_adapter import CsvAdapter
from .docx_adapter import DocxAdapter
from .export import CsvWriter, DocumentWriter, MarkdownWriter, TextWriter, XlsxWriter, neutral_name
from .image_adapter import ImageAdapter
from .inventory import collect_hidden, unsupported_parts
from .json_adapter import JsonAdapter
from .ocr import available as ocr_available
from .page_writer import PageDownloadWriter
from .pdf_adapter import PdfAdapter
from .txt_adapter import TxtAdapter
from .xlsx_adapter import XlsxAdapter

__all__ = [
    "TxtAdapter", "CsvAdapter", "DocxAdapter", "PdfAdapter", "ImageAdapter", "XlsxAdapter", "JsonAdapter",
    "MarkdownWriter", "TextWriter", "CsvWriter", "XlsxWriter", "DocumentWriter", "PageDownloadWriter", "neutral_name",
    "collect_hidden", "unsupported_parts", "ocr_available",
]
