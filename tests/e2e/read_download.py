"""Print the visible text of a downloaded .docx or .pdf, read with the upload adapters (D-25).

Used by app/ui/e2e/formats.mjs. Synthetic data only; prints to stdout and writes nothing.
usage: python tests/e2e/read_download.py <file> <docx|pdf>
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from documents import DocxAdapter, PdfAdapter  # noqa: E402


def main() -> None:
    path, fmt = sys.argv[1], sys.argv[2]
    adapter = {"docx": DocxAdapter(), "pdf": PdfAdapter()}[fmt]
    doc = adapter.read(Path(path).read_bytes(), "download")
    if doc.unsupported or any(u.hidden for u in doc.units):
        sys.exit("the download holds content that cannot be checked")
    sys.stdout.write("\n".join(u.text for u in doc.units))


if __name__ == "__main__":
    main()
