"""Text recognition for the Mac app that starts on every macOS the app promises (R1.1; decision D-57).

    python scripts/mac_tesseract.py build/tesseract-macos       # on the Mac that builds the app

Homebrew builds Tesseract for the macOS of the build machine, so the app of 1.5.1 read pictures only on macOS 15.4 and
later. This takes the same program from conda-forge, built for macOS 11, from the packages listed with their SHA-256 in
packaging/macos/tesseract.json, and writes one folder with the program, the libraries it loads (its own C++ library
among them), the English data, the output settings and the licences. Nothing else of the packages is kept. The build
machine's tests read pictures with this folder (DEID_TESSERACT), and scripts/build_launcher.py --tesseract puts it in the
app. Needs the network, and `zstandard` (requirements-build.txt).

To take newer versions, resolve `tesseract` and `libarchive=*=lgpl*` for osx-arm64 (the default libarchive brings the
GPL library lzo) and write the packages whose files are loaded into the list.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import io
import json
import os
import plistlib
import posixpath
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = ROOT / "packaging" / "macos" / "tesseract.json"
PROGRAM = "bin/tesseract"
DATA = ("share/tessdata/eng.traineddata", "share/tessdata/osd.traineddata")      # English only (documents/ocr.py LANGUAGE)
CONFIGS = "share/tessdata/configs/"
NOTICE = """Tesseract OCR (https://github.com/tesseract-ocr/tesseract), Apache License 2.0.
Bundled with ClinicSafeAI to read text in pictures and scanned pages on this computer. Only the program, the libraries
it loads, the English language data and the output settings are included, as built by conda-forge. The licence texts are
in the folder "licences":

"""
APPLE_SILICON = 0x0100000C


@dataclasses.dataclass(frozen=True)
class Package:
    """One conda-forge package, pinned by its checksum."""

    name: str
    version: str
    url: str
    sha256: str
    licence: str


@dataclasses.dataclass(frozen=True)
class MachO:
    """What the header of a Mac program or library says."""

    least_macos: tuple[int, int]      # the oldest macOS it starts on
    loads: tuple[str, ...]            # the libraries it names


def read_macho(data: bytes) -> MachO | None:
    """Reads the header of a 64-bit Mac program or library.

    Args:
        data: The file, for one processor or for several (then the Apple silicon part is read).

    Returns:
        What its header says, or None when it is no such file.
    """
    if data[:4] == b"\xca\xfe\xba\xbe":
        parts = struct.unpack_from(">I", data, 4)[0] if len(data) >= 8 else 0
        if not 0 < parts < 20 or len(data) < 8 + 20 * parts:      # a Java class starts with the same four bytes
            return None
        for i in range(parts):
            cpu, _, offset, _, _ = struct.unpack_from(">5I", data, 8 + 20 * i)
            if cpu == APPLE_SILICON:
                return read_macho(data[offset:])
        return None
    if data[:4] != b"\xcf\xfa\xed\xfe" or len(data) < 32:
        return None
    least, loads, at = (0, 0), [], 32
    for _ in range(struct.unpack_from("<I", data, 16)[0]):
        command, size = struct.unpack_from("<2I", data, at)
        if command in (0x32, 0x24):                                # LC_BUILD_VERSION, LC_VERSION_MIN_MACOSX
            version = struct.unpack_from("<I", data, at + (12 if command == 0x32 else 8))[0]
            least = (version >> 16, version >> 8 & 0xFF)
        elif command in (0xC, 0x80000018, 0x8000001F):             # LC_LOAD_DYLIB, its weak and re-exporting forms
            start = at + struct.unpack_from("<I", data, at + 8)[0]
            loads.append(data[start:at + size].split(b"\0")[0].decode())
        at += size
    return MachO(least, tuple(loads))


def pinned(path: Path = PINS) -> list[Package]:
    """The packages of packaging/macos/tesseract.json."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    return [Package(r["name"], r["version"], r["url"], r["sha256"], r["licence"]) for r in rows]


def _download(url: str) -> bytes:
    for wait in (5, 20, 60, None):
        try:
            with urllib.request.urlopen(url, timeout=120) as answer:      # noqa: S310  (https addresses of the pinned list)
                return answer.read()
        except OSError:
            if wait is None:
                raise
            print(f"No answer for {url}, trying again in {wait} s", flush=True)
            time.sleep(wait)
    raise AssertionError("unreachable")


def _members(package: bytes) -> Iterator[tuple[str, bytes | None, str]]:
    """The files of a .conda package that can matter here: name, content (None for a link) and the link's target."""
    import zstandard

    with zipfile.ZipFile(io.BytesIO(package)) as outer:
        for part in (n for n in outer.namelist() if n.endswith(".tar.zst")):
            with zstandard.ZstdDecompressor().stream_reader(io.BytesIO(outer.read(part))) as raw, tarfile.open(fileobj=raw, mode="r|") as tar:
                for member in tar:
                    name = member.name
                    wanted = (name == PROGRAM or name in DATA or name.startswith((CONFIGS, "info/licenses/"))
                              or name.startswith("lib/") and name.endswith(".dylib"))
                    if wanted and member.issym():
                        yield name, None, posixpath.normpath(posixpath.join(posixpath.dirname(name), member.linkname))
                    elif wanted and member.isfile():
                        yield name, tar.extractfile(member).read(), ""


def _libraries(files: dict[str, bytes], links: dict[str, str]) -> dict[str, bytes]:
    """The libraries the program loads, and those they load, each under the name it is asked for by."""
    found: dict[str, bytes] = {}
    asked = list(read_macho(files[PROGRAM]).loads)
    while asked:
        load = asked.pop()
        name = posixpath.basename(load)
        if not load.startswith("@") or name in found:              # a full path is a part of macOS
            continue
        path = f"lib/{name}"
        content = files.get(links.get(path, path))
        if content is None:
            raise SystemExit(f"No package holds {name}, which the text recognition loads.")
        found[name] = content
        asked += read_macho(content).loads
    return found


def assemble(packages: list[Package], target: Path) -> Path:
    """Writes the folder of text recognition that goes into the app.

    Args:
        packages: The pinned packages.
        target: The folder to write; what it held is removed.

    Returns:
        `target`, with the program `tesseract`, `lib/`, `tessdata/`, `licences/` and NOTICE.txt.

    Raises:
        SystemExit: A package differs from its checksum, or a library is in none of them.
    """
    files: dict[str, bytes] = {}
    links: dict[str, str] = {}
    texts: dict[str, bytes] = {}
    for package in packages:
        data = _download(package.url)
        if hashlib.sha256(data).hexdigest() != package.sha256:
            raise SystemExit(f"{package.name} {package.version} is not the package that was pinned; nothing was built.")
        for name, content, link in _members(data):
            if name.startswith("info/licenses/"):
                texts[f"{package.name}-{posixpath.basename(name).removesuffix('.txt')}.txt"] = content or b""
            elif content is None:
                links[name] = link
            else:
                files[name] = content
    out = {"tesseract": files[PROGRAM], **{f"lib/{n}": c for n, c in _libraries(files, links).items()},
           **{f"licences/{n}": c for n, c in texts.items()},
           **{n.removeprefix("share/"): c for n, c in files.items() if n in DATA or n.startswith(CONFIGS)},
           "NOTICE.txt": (NOTICE + "".join(f"{p.name} {p.version} ({p.licence})\n" for p in packages)).encode()}
    shutil.rmtree(target, ignore_errors=True)
    for name, content in out.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    os.chmod(target / "tesseract", 0o755)
    return target


def sign(folder: Path) -> None:
    """Points the program at the `lib` folder beside it and signs what was changed (macOS only; ad-hoc, decision D-4)."""
    program = str(folder / "tesseract")
    subprocess.run(["install_name_tool", "-rpath", "@loader_path/../lib", "@loader_path/lib", program], check=True)
    for path in [*sorted((folder / "lib").iterdir()), folder / "tesseract"]:
        subprocess.run(["codesign", "--force", "--sign", "-", str(path)], check=True)


def needs_newer_macos(app: Path) -> list[str]:
    """The files in a Mac app that need a newer macOS than the app promises (LSMinimumSystemVersion)."""
    promise = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())["LSMinimumSystemVersion"]
    major, _, minor = promise.partition(".")
    newer = []
    for path in sorted(p for p in app.rglob("*") if p.is_file() and not p.is_symlink()):
        with path.open("rb") as f:
            if f.read(4) not in (b"\xcf\xfa\xed\xfe", b"\xca\xfe\xba\xbe"):
                continue
        header = read_macho(path.read_bytes())
        if header is not None and header.least_macos > (int(major), int(minor or 0)):
            newer.append(f"{path.relative_to(app).as_posix()} (macOS {header.least_macos[0]}.{header.least_macos[1]})")
    return newer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", type=Path, help="the folder to write")
    target = assemble(pinned(), parser.parse_args(argv).target)
    if sys.platform == "darwin":
        sign(target)
        subprocess.run([str(target / "tesseract"), "--version"], check=True)
    else:
        print("Not on a Mac: the program was neither changed nor signed, so it can be looked at but not shipped.")
    print(f"Text recognition for the Mac app: {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
