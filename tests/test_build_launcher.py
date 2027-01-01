"""The app handed to clinics must carry the review screen built from the current source."""
import importlib.util
import os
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
    build_launcher.bundle_tesseract(folder, target, pins=tmp_path / "no-list.json")
    names = sorted(p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file())
    assert names == ["LICENSE", "NOTICE.txt", "libleptonica-6.dll", "libtesseract-5.dll", "tessdata/configs/tsv",
                     "tessdata/eng.traineddata", "tesseract.exe"]
    (folder / "tessdata" / "configs" / "tsv").unlink()
    assert "tessdata/configs/tsv" in build_launcher.tesseract_problem(folder)


def test_d40_text_recognition_is_bundled_only_on_windows_and_macos(tmp_path, monkeypatch):
    monkeypatch.setattr(build_launcher.sys, "platform", "linux")
    assert "Windows and macOS" in build_launcher.tesseract_problem(_tesseract(tmp_path))


def test_d40_the_app_bundle_takes_its_version_from_the_build():
    spec_text = (ROOT / "app" / "launcher" / "clinicsafeai.spec").read_text(encoding="utf-8")
    assert '"CFBundleShortVersionString": VERSION' in spec_text      # never a number typed by hand
