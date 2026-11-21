"""Build the one-click launcher with PyInstaller (MVP plan; spec section 12).

    python scripts/build_launcher.py                     # dist/ClinicSafeAI (Windows) or dist/ClinicSafeAI.app (macOS)
    python scripts/build_launcher.py --models models     # also copy the checked model folder next to the app
    python scripts/build_launcher.py --zip               # and pack dist/ClinicSafeAI-<system>.zip for hand-over

Needs requirements-build.txt and the review screen built (cd app/ui && npm ci && npm run build).
Build on the system the app is for: PyInstaller does not cross-build (Windows on Windows, macOS on
macOS). The models are copied, never downloaded, and the copy is checked against MANIFEST.json the
same way the app checks it at start-up.
"""

from __future__ import annotations

import argparse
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
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--distpath", str(DIST),
                    "--workpath", str(ROOT / "build" / "pyinstaller"), str(SPEC)], check=True, cwd=ROOT)

    app = DIST / ("ClinicSafeAI.app" if sys.platform == "darwin" else "ClinicSafeAI")
    folder = DIST if sys.platform == "darwin" else app            # where the models folder goes
    if args.models:
        target = folder / "models"
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(args.models, target, ignore=shutil.ignore_patterns(".cache", "*.lock"))
        _check_models(target)
    print(f"Built {app}")
    if args.zip:
        return _pack(app, bool(args.models))
    return 0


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
