"""Build the one-file installer for this system (spec R1.1, R1.4, R1.5; decision D-34).

    python scripts/build_launcher.py --models models      # first: the app with its checked models
    python scripts/build_installer.py                      # then: the installer in dist/installer/

Windows: dist/installer/ClinicSafeAI-Setup-<version>.exe, made with Inno Setup 6 (ISCC.exe on PATH,
in "C:\\Program Files (x86)\\Inno Setup 6", or given with --iscc). If the program and models do not
fit in one 2 GB setup file, the setup is split into Setup.exe plus .bin files kept together.

macOS: dist/installer/ClinicSafeAI-<version>.dmg with ClinicSafeAI.app (the models inside the app,
where the launcher looks for them) and a link to Applications, so the physician drags one icon. The
image is one file while a release can hold it (2.14 GB); a larger one is split into parts.

Nothing is downloaded. The models are checked against MANIFEST.json before they are packed, the
same check the app runs at every start. Build on the system the installer is for.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
OUT = DIST / "installer"
ISS = ROOT / "packaging" / "windows" / "ClinicSafeAI.iss"


def version() -> str:
    sys.path.insert(0, str(ROOT))
    from deid import __version__

    return __version__


def check_models(folder: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from deid import models

    if not (folder / models.MANIFEST_NAME).is_file():
        raise SystemExit(f"No {models.MANIFEST_NAME} in {folder}: build the app with --models first.")
    for entry in models._entries(folder / models.MANIFEST_NAME):
        path = Path(str(entry.get("path", "")))
        if path.name and (folder / path.name).is_dir():
            models.verify_model_dir(str(folder / path.name))
    print(f"Models checked against {folder / models.MANIFEST_NAME}")


def find_iscc(given: str | None) -> str:
    candidates = [given] if given else []
    candidates += [shutil.which("ISCC") or "", shutil.which("iscc") or "",
                   *(str(found) for name, usual in (("ProgramFiles(x86)", r"C:\Program Files (x86)"), ("ProgramFiles", r"C:\Program Files"))
                     for found in sorted(Path(os.environ.get(name, usual)).glob("Inno Setup */ISCC.exe")))]          # 6 comes before a later one
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Inno Setup 6 not found. Install it (choco install innosetup) or pass --iscc <path to ISCC.exe>.")


MAX_FILE_BYTES = 2_000_000_000            # one part of an installer that is split
MAX_WHOLE_BYTES = 2_140_000_000           # one file in a GitHub release: under 2 GiB (2,147,483,648 bytes)


def windows(iscc: str, ver: str, *, split: bool = False) -> list[Path]:
    app = DIST / "ClinicSafeAI"
    if not (app / "ClinicSafeAI.exe").is_file():
        raise SystemExit("dist/ClinicSafeAI/ClinicSafeAI.exe not found: run scripts/build_launcher.py --models models first.")
    check_models(app / "models")
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("ClinicSafeAI-Setup-*"):
        old.unlink()
    command = [iscc, "/Q", f"/DAppVersion={ver}", f"/DSourceDir={app}", f"/DOutputDir={OUT}", str(ISS)]
    if not split:
        done = subprocess.run(command, cwd=ISS.parent)
        # Inno Setup can succeed even though the result exceeds our release asset limit.
        split = done.returncode != 0 or any(f.stat().st_size > MAX_FILE_BYTES for f in OUT.glob("ClinicSafeAI-Setup-*"))
    if split:
        print("Building Setup.exe with .bin parts.", file=sys.stderr)
        subprocess.run(command[:-1] + ["/DSpan=1", str(ISS)], cwd=ISS.parent, check=True)
    files = sorted(OUT.glob("ClinicSafeAI-Setup-*"))
    if split and not any(f.suffix.lower() == ".bin" for f in files):
        raise SystemExit("Inno Setup did not write the data parts.")
    if not any(f.suffix.lower() == ".exe" for f in files):
        raise SystemExit("Inno Setup did not write the installer.")
    if any(f.stat().st_size > MAX_FILE_BYTES for f in files):
        raise SystemExit("A setup part is over 2 GB, which a GitHub release cannot hold.")
    return files


def seal(app: Path) -> None:
    """Sign the app again after the models went inside it (ad-hoc, no certificate: decision D-4).

    PyInstaller signs the app when it builds it; that signature lists every file inside. A file
    added afterwards no longer matches the list, and macOS then reports a downloaded app as
    "damaged" with no way to open it, instead of asking once (Open Anyway, docs/install/INSTALL.md).
    The check after signing stops the build if the app still does not match its own list."""
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", str(app)], check=True)


def macos(ver: str) -> list[Path]:
    app = DIST / "ClinicSafeAI.app"
    models = DIST / "models"
    if not app.is_dir():
        raise SystemExit("dist/ClinicSafeAI.app not found: run scripts/build_launcher.py --models models first.")
    check_models(models)
    stage = DIST / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    staged_app = stage / app.name
    subprocess.run(["ditto", str(app), str(staged_app)], check=True)          # keeps the bundle's links
    subprocess.run(["ditto", str(models), str(staged_app / "Contents" / "Resources" / "models")], check=True)
    check_models(staged_app / "Contents" / "Resources" / "models")
    seal(staged_app)
    (stage / "Applications").symlink_to("/Applications")
    OUT.mkdir(parents=True, exist_ok=True)
    dmg = OUT / f"ClinicSafeAI-{ver}.dmg"
    dmg.unlink(missing_ok=True)
    # LZMA (ULMO, macOS 10.15 and later; the app needs macOS 14) packs the models tighter than zlib.
    subprocess.run(["hdiutil", "create", "-volname", "ClinicSafeAI", "-srcfolder", str(stage), "-fs", "HFS+",
                    "-format", "ULMO", "-ov", str(dmg)], check=True)
    shutil.rmtree(stage, ignore_errors=True)
    if dmg.stat().st_size <= MAX_WHOLE_BYTES:      # one file to open (R1.1); 1.3.1 is 2.06 GB
        return [dmg]
    # Like the Windows .bin parts: GitHub release files are limited to 2 GiB, so a larger image is
    # split into ClinicSafeAI-<v>.dmg plus .002.dmgpart parts, which macOS opens together from one
    # folder (double-click the .dmg).
    whole = dmg.with_name(dmg.stem + "-whole.dmg")
    dmg.rename(whole)
    subprocess.run(["hdiutil", "segment", "-o", str(OUT / dmg.stem), "-segmentSize", "1900m", str(whole)], check=True)
    whole.unlink()
    parts = sorted(OUT.glob(f"{dmg.stem}*.dmg*"))
    if dmg not in parts or any(p.stat().st_size > MAX_FILE_BYTES for p in parts):
        raise SystemExit("The disk image could not be split into parts under 2 GB.")
    return parts


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--iscc", help="path to Inno Setup's ISCC.exe (Windows)")
    parser.add_argument("--split-windows", action="store_true", help="Build the Windows installer in parts immediately")
    args = parser.parse_args(argv)
    ver = version()
    if sys.platform == "win32":
        files = windows(find_iscc(args.iscc), ver, split=args.split_windows)
    elif sys.platform == "darwin":
        files = macos(ver)
    else:
        print("Installers are built on Windows (Setup.exe) and macOS (.dmg).", file=sys.stderr)
        return 2
    for f in files:
        print(f"Built {f} ({f.stat().st_size / 1e9:.2f} GB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
