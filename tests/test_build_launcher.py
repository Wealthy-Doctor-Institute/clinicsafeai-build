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
