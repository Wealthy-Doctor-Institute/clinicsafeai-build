"""Build the one-click launcher with PyInstaller (MVP plan; spec section 12).

    python scripts/build_launcher.py                     # dist/ClinicSafeAI (Windows) or dist/ClinicSafeAI.app (macOS)
    python scripts/build_launcher.py --models models     # also copy the checked model folder next to the app
    python scripts/build_launcher.py --zip               # and pack dist/ClinicSafeAI-<system>.zip for hand-over
    python scripts/build_launcher.py --tesseract "C:\\Program Files\\Tesseract-OCR"   # Windows: bundle text recognition
    python scripts/build_launcher.py --tesseract "$(brew --prefix)"                  # macOS: the same, from Homebrew

Needs requirements-build.txt and the review screen built (cd app/ui && npm ci && npm run build).
Build on the system the app is for: PyInstaller does not cross-build (Windows on Windows, macOS on
macOS). The models are copied, never downloaded, and the copy is checked against MANIFEST.json the
same way the app checks it at start-up.

Text recognition (D-32): on Windows, --tesseract copies the Tesseract program, its DLLs, the
English language data and the output settings into a `tesseract` folder next to ClinicSafeAI.exe,
where documents/ocr.py looks first; scripts/windows_signing.py then signs those files with the
rest. On macOS, --tesseract takes the Homebrew folder (brew --prefix, after brew install
tesseract): the program is handed to PyInstaller, which collects the libraries it needs, points
them at the copies inside the app and signs them with the rest of the app; the English data, the
output settings and the licences go into the app's `tesseract` folder (D-40). A Mac app built
without --tesseract uses a Tesseract installed with Homebrew on that Mac, when there is one.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "app" / "launcher" / "clinicsafeai.spec"
DIST = ROOT / "dist"


UI = ROOT / "app" / "ui"
UI_SOURCES = ("src", "public", "index.html", "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json")


def review_screen_problem(ui: Path = UI) -> str | None:
    """Why the built review screen (app/ui/dist) cannot be packed, or None. A screen built before
    its latest source change would ship the old screen in an app that is handed to clinics."""
    index = ui / "dist" / "index.html"
    if not index.is_file():
        return "Build the review screen first: cd app/ui && npm ci && npm run build"
    built = index.stat().st_mtime
    for name in UI_SOURCES:
        path = ui / name
        files = sorted(path.rglob("*")) if path.is_dir() else [path]
        changed = next((f for f in files if f.is_file() and f.stat().st_mtime > built), None)
        if changed is not None:
            return (f"The review screen was built before {changed.relative_to(ui).as_posix()} changed. "
                    "Build it again: cd app/ui && npm run build")
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", help="model folder with MANIFEST.json to place next to the app")
    parser.add_argument("--tesseract", help="text recognition to bundle: on Windows the Tesseract folder "
                        "(tesseract.exe, DLLs, tessdata), on macOS the Homebrew folder (brew --prefix)")
    parser.add_argument("--zip", action="store_true", help="pack the app (and models) into one zip file")
    parser.add_argument("--zip-only", action="store_true",
                        help="only pack an app built before (after signing it: scripts/windows_signing.py)")
    args = parser.parse_args(argv)
    if args.zip_only:
        return _pack(DIST / ("ClinicSafeAI.app" if sys.platform == "darwin" else "ClinicSafeAI"),
                     (DIST / "models").is_dir() if sys.platform == "darwin" else True)

    problem = review_screen_problem()
    if problem:
        print(problem, file=sys.stderr)
        return 2
    if args.models and not (Path(args.models) / "MANIFEST.json").is_file():
        print(f"No MANIFEST.json in {args.models}; run scripts/fetch_models.py first.", file=sys.stderr)
        return 2
    if args.tesseract:
        problem = tesseract_problem(Path(args.tesseract))
        if problem:
            print(problem, file=sys.stderr)
            return 2
    env = dict(os.environ)
    if args.tesseract and sys.platform == "darwin":
        env.update(stage_mac_tesseract(Path(args.tesseract), ROOT / "build" / "tesseract-macos"))
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
                    "--workpath", str(ROOT / "build" / "pyinstaller"), str(SPEC)], check=True, cwd=ROOT, env=env)

    app = DIST / ("ClinicSafeAI.app" if sys.platform == "darwin" else "ClinicSafeAI")
    folder = DIST if sys.platform == "darwin" else app            # where the models folder goes
    if args.models:
        target = folder / "models"
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(args.models, target, ignore=shutil.ignore_patterns(".cache", "*.lock"))
        _check_models(target)
    if args.tesseract and sys.platform == "win32":
        copied = bundle_tesseract(Path(args.tesseract), app / "tesseract")
        print(f"Text recognition bundled: {copied} files in {app / 'tesseract'}")
    if args.tesseract and sys.platform == "darwin":
        inside = app / "Contents" / "Frameworks" / "tesseract" / "tesseract"
        if not inside.is_file():
            print(f"Text recognition is not in the app ({inside} is missing).", file=sys.stderr)
            return 2
        print(f"Text recognition bundled: {inside}")
    print(f"Built {app}")
    if args.zip:
        return _pack(app, bool(args.models))
    return 0


TESSDATA = ("eng.traineddata", "osd.traineddata")          # English only (documents/ocr.py LANGUAGE)
NOTICE = """Tesseract OCR (https://github.com/tesseract-ocr/tesseract), Apache License 2.0.
Bundled with ClinicSafeAI to read text in pictures and scanned pages on this computer.
Only the program, its libraries, the English language data and the output settings are included.
"""
MAC_NOTICE = """The libraries are the ones Homebrew installs for Tesseract (Leptonica and the picture and
compression libraries it uses), each under its own open-source licence.
"""


MAC_NEEDS = ("bin/tesseract", "share/tessdata/eng.traineddata", "share/tessdata/configs/tsv")
MAC_LICENCES = (("opt/tesseract/LICENSE", "LICENSE-tesseract.txt"),
                ("opt/leptonica/leptonica-license.txt", "LICENSE-leptonica.txt"))


def tesseract_problem(folder: Path) -> str | None:
    """Why `folder` cannot be bundled as the app's text recognition, or None."""
    if sys.platform == "darwin":
        for need in MAC_NEEDS:
            if not (folder / need).is_file():
                return (f"{folder} has no {need}: point --tesseract at the Homebrew folder "
                        "(brew --prefix) after brew install tesseract.")
        return None
    if sys.platform != "win32":
        return "--tesseract is for Windows and macOS builds."
    for need in ("tesseract.exe", "tessdata/eng.traineddata", "tessdata/configs/tsv"):
        if not (folder / need).is_file():
            return f"{folder} has no {need}: point --tesseract at a Tesseract 5 installation folder."
    return None


def stage_mac_tesseract(prefix: Path, stage: Path) -> dict[str, str]:
    """macOS: what app/launcher/clinicsafeai.spec needs to put text recognition inside the app.

    The program stays where Homebrew keeps it, so PyInstaller follows its library references,
    copies those libraries into the app, points the program at the copies and signs them. The
    English data, the output settings and the licences are copied to `stage`; training tools and
    other languages are left out. Returns the two environment variables the spec reads."""
    shutil.rmtree(stage, ignore_errors=True)
    (stage / "tessdata" / "configs").mkdir(parents=True)
    share = prefix / "share" / "tessdata"
    for name in TESSDATA:
        if (share / name).is_file():
            shutil.copy2(share / name, stage / "tessdata" / name)
    for path in sorted(p for p in (share / "configs").iterdir() if p.is_file()):
        shutil.copy2(path, stage / "tessdata" / "configs" / path.name)
    for source, name in MAC_LICENCES:
        if (prefix / source).is_file():
            shutil.copy2(prefix / source, stage / name)
    (stage / "NOTICE.txt").write_text(NOTICE + MAC_NOTICE, encoding="utf-8")
    return {"CLINICSAFEAI_TESSERACT_PROGRAM": str((prefix / "bin" / "tesseract").resolve()),
            "CLINICSAFEAI_TESSERACT_DATA": str(stage)}


def bundle_tesseract(source: Path, target: Path) -> int:
    """Copy what the app runs: tesseract.exe, the DLLs next to it, the English data and the configs
    (the "tsv" output setting). Training tools, other languages and the uninstaller are left out."""
    shutil.rmtree(target, ignore_errors=True)
    (target / "tessdata" / "configs").mkdir(parents=True)
    files = [source / "tesseract.exe", *sorted(source.glob("*.dll"))]
    files += [p for p in sorted(source.iterdir()) if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING"))]
    for path in files:
        shutil.copy2(path, target / path.name)
    data = [source / "tessdata" / name for name in TESSDATA if (source / "tessdata" / name).is_file()]
    for path in data:
        shutil.copy2(path, target / "tessdata" / path.name)
    configs = sorted(p for p in (source / "tessdata" / "configs").iterdir() if p.is_file())
    for path in configs:
        shutil.copy2(path, target / "tessdata" / "configs" / path.name)
    (target / "NOTICE.txt").write_text(NOTICE, encoding="utf-8")
    return len(files) + len(data) + len(configs) + 1


def _pack(app: Path, with_models: bool) -> int:
    if not app.exists():
        print(f"No app at {app}; build it first.", file=sys.stderr)
        return 2
    system = {"win32": "windows", "darwin": "macos"}.get(sys.platform, sys.platform)
    name = f"ClinicSafeAI-{system}-{platform.machine().lower()}"
    if sys.platform == "darwin":
        archive = _zip_mac(app, DIST / "models" if with_models else None, DIST / f"{name}.zip")
    else:
        archive = shutil.make_archive(str(DIST / name), "zip", root_dir=DIST, base_dir=app.name)
    print(f"Packed {archive}")
    return 0


def _zip_mac(app: Path, models: Path | None, archive: Path) -> Path:
    """ditto keeps the symbolic links inside the .app bundle (a plain zip would copy every file
    twice) and packs ClinicSafeAI.app with the models folder next to it."""
    stage = DIST / "ClinicSafeAI-macos"           # not dist/ClinicSafeAI, which PyInstaller uses
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    subprocess.run(["ditto", str(app), str(stage / app.name)], check=True)
    if models is not None:
        subprocess.run(["ditto", str(models), str(stage / "models")], check=True)
    archive.unlink(missing_ok=True)
    subprocess.run(["ditto", "-c", "-k", "--keepParent", str(stage), str(archive)], check=True)
    return archive


def _check_models(folder: Path) -> None:
    """The same SHA-256 check the app runs before it loads a model (deid/models.py)."""
    sys.path.insert(0, str(ROOT))
    from deid import models

    for entry in models._entries(folder / models.MANIFEST_NAME):
        path = Path(str(entry.get("path", "")))
        if path.name and (folder / path.name).is_dir():
            models.verify_model_dir(str(folder / path.name))
    print(f"Models checked against {folder / models.MANIFEST_NAME}")


if __name__ == "__main__":
    raise SystemExit(main())
