# PyInstaller build of the one-click launcher (MVP plan; spec section 12). Build with
#   python scripts/build_launcher.py            (checks the review screen is built, then runs this)
# Output: dist/ClinicSafeAI/ (Windows: ClinicSafeAI.exe inside it) or dist/ClinicSafeAI.app (macOS).
# The models are not inside the build: they stay a separate, SHA-256-checked folder named "models"
# next to the app (CLAUDE.md invariant 2), added by scripts/build_launcher.py --models.
# Unsigned (decision D-4): Windows SmartScreen and macOS Gatekeeper ask once before the first start.
# -*- mode: python -*-
import os
import re
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve().parents[1]          # noqa: F821 - SPECPATH is set by PyInstaller
VERSION = re.search(r'__version__ = "([^"]+)"', (ROOT / "deid" / "__init__.py").read_text(encoding="utf-8")).group(1)
ASSETS = ROOT / "app" / "launcher" / "assets"

datas = [
    (str(ROOT / "app" / "ui" / "dist"), "app/ui/dist"),        # the review screen
    (str(ROOT / "benchmark"), "benchmark"),                     # read by the report (deid/report.py)
    (str(ASSETS), "app/launcher/assets"),                       # window icon
]
binaries = []
hiddenimports = []
for package in ("app", "deid", "documents", "contracts"):
    hiddenimports += collect_submodules(package)

# Libraries with data files, binaries or entry points that a plain import scan misses.
for package in ("presidio_analyzer", "spacy", "thinc", "en_core_web_lg", "gliner2", "openmed", "transformers",
                "tokenizers", "safetensors", "sqlcipher3", "keyring", "argon2", "pdfminer", "jieba", "pysbd",
                "langcodes", "tldextract", "phonenumbers", "spacy_legacy", "spacy_loggers",
                "cv2",                                          # picture checks and their face detectors (D-47)
                "webview", "clr_loader", "pythonnet"):        # the app window (native.py, D-35)
    try:
        d, b, h = collect_all(package)
    except Exception:                                   # a package that is not installed is skipped
        continue
    datas += d
    binaries += b
    hiddenimports += h
for package in ("spacy", "thinc", "en_core_web_lg", "spacy_legacy", "spacy_loggers", "keyring", "transformers",
                "tokenizers", "huggingface_hub", "safetensors", "torch", "tqdm", "regex", "requests", "packaging",
                "filelock", "numpy", "pyyaml", "gliner2", "openmed", "presidio_analyzer"):
    try:
        datas += copy_metadata(package)
    except Exception:
        continue
# OpenMed reads its model list from models.jsonl, installed at the top of site-packages
# (openmed/core/registry_service.py: Path(__file__).parents[2] / "models.jsonl").
import openmed                                           # noqa: E402

_openmed_list = Path(openmed.__file__).resolve().parents[1] / "models.jsonl"
if _openmed_list.is_file():
    datas.append((str(_openmed_list), "."))
# Text recognition inside the Mac app (D-40; scripts/build_launcher.py --tesseract on macOS). The
# program is listed as a binary, so PyInstaller copies the libraries it loads, points it at those
# copies and signs them; documents/ocr.py finds it in the `tesseract` folder of the app. On Windows
# the build script copies the Tesseract folder next to ClinicSafeAI.exe instead.
_program = os.environ.get("CLINICSAFEAI_TESSERACT_PROGRAM")
_data = os.environ.get("CLINICSAFEAI_TESSERACT_DATA")
if sys.platform == "darwin" and _program and _data:
    binaries.append((_program, "tesseract"))
    for _path in sorted(Path(_data).rglob("*")):
        if _path.is_file():
            datas.append((str(_path), (Path("tesseract") / _path.relative_to(_data).parent).as_posix()))
hiddenimports += ["webview.platforms.edgechromium" if sys.platform == "win32" else "webview.platforms.cocoa",
                  "keyring.backends.Windows", "keyring.backends.macOS", "uvicorn.lifespan.on",
                  "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.websockets.auto", "uvicorn.loops.auto"]

a = Analysis(                                            # noqa: F821
    [str(ROOT / "app" / "launcher" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["streamlit", "azure", "matplotlib", "IPython", "notebook", "pytest", "tensorboard", "torchvision",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "tests", "streamlit_app"],
    # The spaCy model's files are kept as plain files: deid/models.py checks every file of the
    # package against MANIFEST.json before load, so its .py files must exist on disk.
    module_collection_mode={"en_core_web_lg": "py"},
    noarchive=False,
)
pyz = PYZ(a.pure)                                        # noqa: F821
exe = EXE(                                               # noqa: F821
    pyz, a.scripts, [], exclude_binaries=True, name="ClinicSafeAI",
    console=False,                                       # a window, not a terminal
    icon=str(ASSETS / ("icon.ico" if sys.platform == "win32" else "icon.icns")),
    upx=False,                                           # UPX-packed files trip virus scanners
)
coll = COLLECT(exe, a.binaries, a.datas, name="ClinicSafeAI", upx=False)   # noqa: F821
if sys.platform == "darwin":
    app = BUNDLE(                                        # noqa: F821
        coll, name="ClinicSafeAI.app", icon=str(ASSETS / "icon.icns"), bundle_identifier="ai.clinicsafe.desktop",
        info_plist={"CFBundleDisplayName": "ClinicSafeAI", "CFBundleShortVersionString": VERSION,
                    "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "14.0"},
    )
