"""Start the built ClinicSafeAI app in the desktop workflow and wait for it (Windows and macOS).

The built app is a windowed program: on Windows it has no console, so the self-test writes its
lines to a report file, which is printed here. Exit code: the app's own.

    python .github/scripts/run_built_app.py --home <empty folder> [--window] [--app <program>] -- <app arguments>

--app runs an installed copy (the installer workflow) instead of the one in dist/.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def built_app() -> Path:
    if sys.platform == "darwin":
        return ROOT / "dist" / "ClinicSafeAI.app" / "Contents" / "MacOS" / "ClinicSafeAI"
    return ROOT / "dist" / "ClinicSafeAI" / ("ClinicSafeAI.exe" if sys.platform == "win32" else "ClinicSafeAI")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", required=True)
    parser.add_argument("--window", action="store_true")
    parser.add_argument("--app", help="the program to start (default: the build in dist/)")
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    rest = [a for a in args.rest if a != "--"]
    Path(args.home).mkdir(parents=True, exist_ok=True)
    report = Path(tempfile.mkdtemp()) / "report.txt"
    if not args.window:
        rest += ["--report", str(report)]
    env = {**os.environ, "CLINICSAFEAI_HOME": args.home}
    program = Path(args.app) if args.app else built_app()
    done = subprocess.run([str(program), *rest], env=env, timeout=1200, check=False)
    if report.is_file():
        print(report.read_text(encoding="utf-8"))
    print(f"exit code {done.returncode}")
    return done.returncode


if __name__ == "__main__":
    raise SystemExit(main())
