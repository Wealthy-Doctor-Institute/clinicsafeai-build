"""Print the visible text of a downloaded .docx, .pdf or .xlsx, read with the upload adapters (D-25).

Used by app/ui/e2e/formats.mjs. Synthetic data only; prints to stdout and writes nothing.
usage: python tests/e2e/read_download.py <file> <docx|pdf|xlsx>
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import re  # noqa: E402

from documents import DocxAdapter, PdfAdapter, XlsxAdapter  # noqa: E402


def main() -> None:
    path, fmt = sys.argv[1], sys.argv[2]
    adapter = {"docx": DocxAdapter(), "pdf": PdfAdapter(), "xlsx": XlsxAdapter()}[fmt]
    doc = adapter.read(Path(path).read_bytes(), "download")
    # An Excel download holds one kind of hidden text: its neutral sheet names (Sheet1, Sheet2...).
    hidden = [u for u in doc.units if u.hidden
              and not (fmt == "xlsx" and u.locator.field == "sheet_name" and re.fullmatch(r"Sheet\d{1,4}", u.text))]
    if doc.unsupported or hidden:
        sys.exit("the download holds content that cannot be checked")
    sys.stdout.write("\n".join(u.text for u in doc.units if not u.hidden))


if __name__ == "__main__":
    main()
