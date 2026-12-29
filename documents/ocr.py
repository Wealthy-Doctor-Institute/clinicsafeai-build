"""Text in pictures, read with Tesseract OCR (contract 0.3.0, decision D-32).

Tesseract runs as a separate program on this computer. The picture goes in through standard input
and the words come back through standard output, so neither the picture nor its text is ever
written to disk (CLAUDE.md invariant 4), and Tesseract is given no address to fetch (invariant 1).
Its messages are never logged: they can quote the picture's text.

Where Tesseract is found, first match wins: the program named by DEID_TESSERACT, a `tesseract`
folder next to the built app (scripts/build_launcher.py --tesseract), the PATH (development runs
only), Homebrew's folders on macOS, and on Windows the folders the Tesseract installers use. Its language data is taken from a `tessdata`
folder next to the program when there is one, otherwise from Tesseract's own default.

Words read with a confidence under MIN_CONFIDENCE are dropped: their text is not checked and,
in a page download, their pixels are painted over (documents/page_writer.py). The adapters say so
in a warning.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

MIN_CONFIDENCE = 60          # Tesseract word confidence, 0-100
TIMEOUT_SECONDS = 120        # one picture
LANGUAGE = "eng"


class OcrUnavailable(Exception):
    """Tesseract is not installed, failed or took too long. `code` is safe to log; nothing else is."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Word:
    text: str
    box: tuple[float, float, float, float]   # pixels of the picture that was read: left, top, right, bottom
    confidence: float
    block: int                                # Tesseract's block, paragraph and line numbers
    paragraph: int
    line: int


def _candidates() -> list[Path]:
    named = os.environ.get("DEID_TESSERACT")
    if named:
        return [Path(named)]
    exe = "tesseract.exe" if sys.platform == "win32" else "tesseract"
    found = []
    frozen = getattr(sys, "frozen", False)
    if frozen:
        found += [Path(sys.executable).parent / "tesseract" / exe, Path(getattr(sys, "_MEIPASS", "")) / "tesseract" / exe]
    else:
        # The PATH only for a development run: the built app does not run a program found through
        # the PATH (or, on Windows, the current folder), where another program could take its name.
        on_path = shutil.which("tesseract")
        if on_path:
            found.append(Path(on_path))
    if sys.platform == "darwin":
        found += [Path("/opt/homebrew/bin/tesseract"), Path("/usr/local/bin/tesseract")]   # Homebrew
    if sys.platform == "win32":
        for root in filter(None, (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                                  os.environ.get("LOCALAPPDATA"))):
            found += [Path(root) / "Tesseract-OCR" / exe, Path(root) / "Programs" / "Tesseract-OCR" / exe]
    return found


def tesseract_program() -> Path | None:
    """The Tesseract program to run, or None when it is not installed."""
    for path in _candidates():
        if path.is_file():
            return path
    return None


def available() -> bool:
    return tesseract_program() is not None


def _command(program: Path) -> list[str]:
    command = [str(program), "stdin", "stdout", "-l", LANGUAGE, "--psm", "3"]
    data = program.parent / "tessdata"
    if data.is_dir():
        # Windows: from the program's own folder (`_folder`). Its arguments reach Tesseract in the letters of one language
        # only, so the name of a folder such as C:\Users\王 would be lost on the way.
        command += ["--tessdata-dir", data.name if _folder(program) else str(data)]
    return command + ["tsv"]


def _folder(program: Path) -> str | None:
    """The folder Tesseract is started in: on Windows its own, elsewhere this process's."""
    return str(program.parent.absolute()) if sys.platform == "win32" else None


def read_words(picture: Image.Image) -> list[Word]:
    """Every word Tesseract reads in `picture`, in reading order, with its confidence."""
    program = tesseract_program()
    if program is None:
        raise OcrUnavailable("tesseract_missing")
    program = program.absolute()
    buffer = io.BytesIO()
    picture.convert("L").save(buffer, format="PNG", compress_level=1)      # the same pixels, packed less tightly but sooner
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)     # no console window on Windows
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "TESSDATA_PREFIX")}
    env["OMP_THREAD_LIMIT"] = "1"
    try:
        done = subprocess.run(_command(program), input=buffer.getvalue(), capture_output=True,
                              timeout=TIMEOUT_SECONDS, env=env, creationflags=flags, check=False, cwd=_folder(program))
    except subprocess.TimeoutExpired:
        raise OcrUnavailable("timeout") from None
    except OSError:
        raise OcrUnavailable("tesseract_failed") from None
    if done.returncode != 0:
        raise OcrUnavailable("tesseract_failed")
    return _parse_tsv(done.stdout.decode("utf-8", errors="replace"))


def _parse_tsv(tsv: str) -> list[Word]:
    words = []
    lines = tsv.splitlines()
    for line in lines[1:]:                    # the first line names the columns
        parts = line.split("\t")
        if len(parts) < 12 or parts[0] != "5":
            continue                          # level 5 is a word
        text = parts[11].strip()
        if not text:
            continue
        try:
            left, top, width, height = (float(v) for v in parts[6:10])
            confidence = float(parts[10])
            block, paragraph, row = int(parts[2]), int(parts[3]), int(parts[4])
        except ValueError:
            continue
        words.append(Word(text, (left, top, left + width, top + height), confidence, block, paragraph, row))
    return words


@dataclass
class Reading:
    """Text read from one area, ready to become a unit: one box per character (None for the spaces
    and line breaks between words), in the caller's coordinates."""

    text: str
    char_boxes: list[tuple[float, float, float, float] | None]
    box: tuple[float, float, float, float]


def blocks(words: list[Word], scale: float = 1.0, offset: tuple[float, float] = (0.0, 0.0)) -> tuple[list[Reading], int]:
    """Group readable words into Tesseract's blocks, each one Reading in reading order. Words under
    MIN_CONFIDENCE are left out; returns the readings and how many words were left out. A box in
    pixels becomes `offset + box * scale` (for a PDF page read at 300 dpi: scale 72 / 300)."""
    dropped = 0
    grouped: dict[int, list[Word]] = {}
    for word in words:
        if word.confidence < MIN_CONFIDENCE:
            dropped += 1
            continue
        grouped.setdefault(word.block, []).append(word)
    readings = []
    ox, oy = offset
    for block in grouped.values():
        text, boxes = "", []
        previous = None
        for word in block:
            if previous is not None:
                gap = "\n" if (word.paragraph, word.line) != previous else " "
                text += gap
                boxes.append(None)
            left, top, right, bottom = (ox + word.box[0] * scale, oy + word.box[1] * scale,
                                        ox + word.box[2] * scale, oy + word.box[3] * scale)
            step = (right - left) / max(len(word.text), 1)
            for i, _ in enumerate(word.text):
                boxes.append((round(left + i * step, 2), round(top, 2), round(left + (i + 1) * step, 2), round(bottom, 2)))
            text += word.text
            previous = (word.paragraph, word.line)
        drawn = [b for b in boxes if b]
        box = (min(b[0] for b in drawn), min(b[1] for b in drawn), max(b[2] for b in drawn), max(b[3] for b in drawn))
        readings.append(Reading(text, boxes, box))
    return readings, dropped


def read_back(picture: Image.Image) -> str:
    """All the text in a finished page download, low-confidence words included: the download
    re-scan must see everything that may be readable (R5.4). Raises OcrUnavailable."""
    lines: dict[tuple[int, int, int], list[str]] = {}
    for word in read_words(picture):
        lines.setdefault((word.block, word.paragraph, word.line), []).append(word.text)
    return "\n".join(" ".join(words) for words in lines.values())
