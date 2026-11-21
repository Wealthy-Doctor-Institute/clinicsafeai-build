"""Write the text of a download that is not plain text to the given file, for app/ui/e2e/formats.mjs
to check that no gold value is left: a page download (.pdf, .png) is read with text recognition, a
workbook (.xlsx) as each sheet's cells. Synthetic data only.

    python tests/e2e/read_download.py <download> <pdf|png|xlsx> <out.txt>
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from documents.export import read_back_xlsx  # noqa: E402
from documents.page_writer import PageDownloadWriter  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    source, fmt, out = argv if argv is not None else sys.argv[1:]
    data = Path(source).read_bytes()
    if fmt == "xlsx":
        text = b"\n".join(piece for _, piece in read_back_xlsx(data))
    else:
        text = PageDownloadWriter().read_back(data, fmt)
    Path(out).write_bytes(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
