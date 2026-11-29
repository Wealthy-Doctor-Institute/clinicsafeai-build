"""The app handed to clinics must carry the review screen built from the current source."""
import importlib.util
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_launcher", ROOT / "scripts" / "build_launcher.py")
build_launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_launcher)


def _ui(tmp_path):
    ui = tmp_path / "ui"
    (ui / "src").mkdir(parents=True)
    (ui / "dist").mkdir()
    (ui / "src" / "App.tsx").write_text("export {};\n")
    (ui / "dist" / "index.html").write_text("<div id=root></div>\n")
    return ui


def test_a_screen_built_before_a_source_change_is_not_packed(tmp_path):
    ui = _ui(tmp_path)
    built = (ui / "dist" / "index.html").stat().st_mtime
    os.utime(ui / "src" / "App.tsx", (built + 60, built + 60))
    problem = build_launcher.review_screen_problem(ui)
    assert problem and "src/App.tsx" in problem and "npm run build" in problem


def test_a_screen_built_after_its_source_is_packed(tmp_path):
    ui = _ui(tmp_path)
    built = (ui / "dist" / "index.html").stat().st_mtime
    os.utime(ui / "src" / "App.tsx", (built - 60, built - 60))
    assert build_launcher.review_screen_problem(ui) is None


def test_a_missing_screen_is_not_packed(tmp_path):
    ui = _ui(tmp_path)
    (ui / "dist" / "index.html").unlink()
    assert "Build the review screen first" in build_launcher.review_screen_problem(ui)


def _tesseract(tmp_path):
    folder = tmp_path / "Tesseract-OCR"
    (folder / "tessdata" / "configs").mkdir(parents=True)
    for name in ("tesseract.exe", "libtesseract-5.dll", "libleptonica-6.dll", "LICENSE", "unins000.exe",
                 "text2image.exe", "tessdata/eng.traineddata", "tessdata/deu.traineddata", "tessdata/configs/tsv"):
        (folder / name).write_bytes(b"synthetic")
    return folder


def test_d32_tesseract_is_bundled_without_training_tools_or_other_languages(tmp_path, monkeypatch):
    folder = _tesseract(tmp_path)
    monkeypatch.setattr(build_launcher.sys, "platform", "win32")
    assert build_launcher.tesseract_problem(folder) is None
    target = tmp_path / "app" / "tesseract"
    build_launcher.bundle_tesseract(folder, target)
    names = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert names == ["LICENSE", "NOTICE.txt", "libleptonica-6.dll", "libtesseract-5.dll", "tessdata/configs/tsv",
                     "tessdata/eng.traineddata", "tesseract.exe"]
    (folder / "tessdata" / "configs" / "tsv").unlink()
    assert "tessdata/configs/tsv" in build_launcher.tesseract_problem(folder)


def _homebrew(tmp_path):
    prefix = tmp_path / "homebrew"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "share" / "tessdata" / "configs").mkdir(parents=True)
    (prefix / "Cellar" / "tesseract" / "5.5.1" / "bin").mkdir(parents=True)
    program = prefix / "Cellar" / "tesseract" / "5.5.1" / "bin" / "tesseract"
    program.write_bytes(b"synthetic")
    try:
        (prefix / "bin" / "tesseract").symlink_to(program)     # as Homebrew links it
    except OSError:                                             # Windows without the symlink right
        shutil.copy2(program, prefix / "bin" / "tesseract")
    for name in ("eng.traineddata", "osd.traineddata", "snum.traineddata", "pdf.ttf", "configs/tsv", "configs/hocr"):
        (prefix / "share" / "tessdata" / name).write_bytes(b"synthetic")
    (prefix / "opt" / "tesseract").mkdir(parents=True)
    (prefix / "opt" / "tesseract" / "LICENSE").write_text("Apache License 2.0\n")
    (prefix / "opt" / "leptonica").mkdir(parents=True)
    (prefix / "opt" / "leptonica" / "leptonica-license.txt").write_text("BSD 2-clause\n")
    return prefix, program


def test_d40_text_recognition_is_staged_for_the_mac_app_from_homebrew(tmp_path, monkeypatch):
    """The Mac app carries its own text recognition (D-40): a physician has no Homebrew. The program
    is taken where Homebrew keeps it, so PyInstaller collects and re-signs its libraries; the
    English data, the output settings and the licences are staged for the app's `tesseract` folder."""
    prefix, program = _homebrew(tmp_path)
    monkeypatch.setattr(build_launcher.sys, "platform", "darwin")
    assert build_launcher.tesseract_problem(prefix) is None
    stage = tmp_path / "stage"
    env = build_launcher.stage_mac_tesseract(prefix, stage)
    assert env == {"CLINICSAFEAI_TESSERACT_PROGRAM": str((prefix / "bin" / "tesseract").resolve()),
                   "CLINICSAFEAI_TESSERACT_DATA": str(stage)}
    names = sorted(p.relative_to(stage).as_posix() for p in stage.rglob("*") if p.is_file())
    assert names == ["LICENSE-leptonica.txt", "LICENSE-tesseract.txt", "NOTICE.txt", "tessdata/configs/hocr",
                     "tessdata/configs/tsv", "tessdata/eng.traineddata", "tessdata/osd.traineddata"]
    (prefix / "share" / "tessdata" / "eng.traineddata").unlink()
    assert "share/tessdata/eng.traineddata" in build_launcher.tesseract_problem(prefix)


def test_d40_text_recognition_is_bundled_only_on_windows_and_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(build_launcher.sys, "platform", "linux")
    assert "Windows and macOS" in build_launcher.tesseract_problem(_tesseract(tmp_path))


def test_d40_the_app_bundle_takes_its_version_and_text_recognition_from_the_build():
    spec_text = (ROOT / "app" / "launcher" / "clinicsafeai.spec").read_text(encoding="utf-8")
    assert "CLINICSAFEAI_TESSERACT_PROGRAM" in spec_text and "CLINICSAFEAI_TESSERACT_DATA" in spec_text
    assert '"CFBundleShortVersionString": VERSION' in spec_text      # never a number typed by hand
