"""What is different on a doctor's Windows PC (R1.1, R3.6, D-65): a user name with letters of other languages, a small screen
with large type, no web view, a file another program holds for a moment. Each failed before its fix."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from app.engine import workspace
from app.launcher import native
from documents import ocr, picture_checks

NAMES = "Jos\u00e9 M\u00fcller \u738b"


@pytest.mark.skipif(not picture_checks.available(), reason="OpenCV is not installed")
def test_d47_faces_are_looked_for_under_a_user_name_with_other_letters(monkeypatch, tmp_path):
    """The app is installed in the user's own folder, and OpenCV opens no file there when its name has such a letter: every
    picture and scan of that user stayed unread."""
    import cv2
    import shutil

    folder = tmp_path / NAMES
    shutil.copytree(cv2.data.haarcascades, folder)
    real = cv2.CascadeClassifier

    def as_on_windows(*path):
        return real(*path) if not path or path[0].isascii() else real()

    monkeypatch.setattr(cv2, "CascadeClassifier", as_on_windows)
    monkeypatch.setattr(cv2.data, "haarcascades", str(folder) + "/")
    monkeypatch.setattr(picture_checks, "_CASCADES", {})
    assert picture_checks.find_marks(Image.new("RGB", (300, 300), "white")) == []


def test_d32_text_recognition_is_given_no_folder_name_on_windows(monkeypatch, tmp_path):
    """Tesseract takes its arguments in the letters of one language only: a folder name in another one is lost on the way."""
    program = tmp_path / NAMES / "tesseract.exe"
    (program.parent / "tessdata").mkdir(parents=True)
    program.write_bytes(b"")
    seen = {}
    monkeypatch.setattr(ocr.sys, "platform", "win32")
    monkeypatch.setattr(ocr, "tesseract_program", lambda: program)
    monkeypatch.setattr(ocr.subprocess, "run", lambda command, **more: seen.update(command=command, **more) or subprocess.CompletedProcess(command, 0, b"", b""))
    assert ocr.read_words(Image.new("L", (50, 20), 255)) == []
    assert all(part.isascii() for part in seen["command"][1:]) and seen["command"][0] == str(program)
    assert (Path(seen["cwd"]) / seen["command"][seen["command"].index("--tessdata-dir") + 1]).is_dir()


@pytest.mark.parametrize("room, maximized", [
    ((1920, 1040), False),                                      # a desk screen
    ((1536, 816), True), ((1280, 672), True), ((960, 492), True)])       # 1920 by 1080 at 125, 150 and 200 percent
def test_r1_1_the_window_fits_a_screen_with_large_type(room, maximized):
    size = native.window_size(room)
    assert size["maximized"] is maximized
    assert size["width"] <= room[0] and size["height"] <= room[1]
    assert size["min_size"][0] <= room[0] and size["min_size"][1] <= room[1]


def test_r1_1_the_window_is_as_before_where_nobody_tells_the_screen():
    assert native.window_size(None) == {"width": 1440, "height": 920, "min_size": (1080, 700), "maximized": False}


def test_r1_1_without_webview2_the_doctor_is_told_and_gets_no_empty_window(monkeypatch):
    """pywebview then takes the old Internet Explorer without a word, and the screen stays white."""
    import sys

    event = type("Event", (list,), {"__iadd__": lambda self, handler: self.append(handler) or self})
    window = SimpleNamespace(confirm_close=True, destroyed=False, events=SimpleNamespace(closed=event(), loaded=event()))
    window.destroy = lambda: setattr(window, "destroyed", not window.confirm_close)              # asked "Quit?" otherwise
    webview = SimpleNamespace(renderer="mshtml", create_window=lambda *a, **k: window, start=lambda work, **k: work())
    monkeypatch.setitem(sys.modules, "webview", webview)
    monkeypatch.setattr(native, "prepare", lambda **k: pytest.fail("the engine was started"))
    with pytest.raises(RuntimeError):
        native.run_native()
    assert window.destroyed


def test_d35_a_file_that_another_program_holds_for_a_moment_is_written_all_the_same(monkeypatch, tmp_path):
    """Windows replaces no file that a virus scanner has open. The preferences and the clinic's server were then not saved."""
    real, refused = os.replace, []

    def replace(source, target):
        if len(refused) < 3:
            refused.append(target)
            raise PermissionError(13, "in use")
        real(source, target)

    monkeypatch.setattr(workspace.os, "replace", replace)
    workspace._write_atomic(tmp_path / "preferences.json", {"a": 1})
    assert (tmp_path / "preferences.json").read_text(encoding="utf-8") == '{"a":1}' and len(refused) == 3
    assert [p.name for p in tmp_path.iterdir()] == ["preferences.json"]


def test_r1_1_an_update_over_the_open_app_closes_all_of_it():
    """Windows ends the engine, a program without a window, only by force (Restart Manager). Setup went on with its files in use."""
    script = (Path(__file__).resolve().parents[1] / "packaging" / "windows" / "ClinicSafeAI.iss").read_text(encoding="utf-8")
    assert "\nCloseApplications=force\n" in script and "goes on working" in script.split("ConfirmUninstall=")[1].splitlines()[0]
