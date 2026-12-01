"""Run ClinicSafeAI's file restore on one downloaded file with invented names for every code and
report whether it works. Reads no saved records. Writes no patient details: only versions, the
error type, its message and the code lines it went through (logs/restore-diag.txt)."""
import platform
import sys
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
LOG = ROOT / "_local_build" / "logs" / "restore-diag.txt"
LOG.parent.mkdir(parents=True, exist_ok=True)
KINDS = {"jpeg": "jpg", "tif": "tiff", "markdown": "md"}
TRIES = [("plain name", "Test Name"), ("accents and other scripts", "Zoë Müller-Łukasz 王小明 Ñúñez")]


def pick() -> Path | None:
    if len(sys.argv) > 1:
        return Path(sys.argv[1])
    import tkinter
    from tkinter import filedialog
    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    name = filedialog.askopenfilename(title="Choose the downloaded file that would not restore")
    root.destroy()
    return Path(name) if name else None


def main() -> int:
    lines = []
    def say(text):
        print(text)
        lines.append(text)
    path = pick()
    if path is None:
        print("No file chosen.")
        return 1
    kind = KINDS.get(path.suffix.lower().lstrip("."), path.suffix.lower().lstrip("."))
    data = path.read_bytes()
    say(f"{platform.platform()} Python {platform.python_version()}")
    try:
        import PIL
        import pypdfium2
        from PIL import features
        say(f"Pillow {PIL.__version__} freetype={features.check('freetype2')} pypdfium2 {pypdfium2.V_PYPDFIUM2}")
    except Exception as exc:
        say(f"versions: {type(exc).__name__}")
    say(f"file type {kind}, {len(data)} bytes")
    code = 0
    for label, value in TRIES:
        try:
            from documents import ocr
            from documents.restore import FileRestore
            if not ocr.tesseract_program():
                say("text recognition program: NOT FOUND")
            started = time.time()
            out, restored, unknown = FileRestore().restore(data, kind, lambda token, v=value: v)
            say(f"OK with {label}: {restored} codes written, {len(unknown)} not matched, {len(out)} bytes, {time.time() - started:.0f} s")
        except BaseException as exc:
            code = 1
            say(f"FAILED with {label}: {type(exc).__module__}.{type(exc).__name__}: {str(exc)[:300]}")
            for frame in traceback.extract_tb(exc.__traceback__):
                say(f"  {Path(frame.filename).name}:{frame.lineno} in {frame.name}")
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
