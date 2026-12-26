"""Text recognition for the Mac app from pinned packages that start on macOS 14 (D-57, R1.1). The library files here are
invented headers of a few hundred bytes; no Mac is needed."""

import hashlib
import io
import json
import plistlib
import struct
import tarfile
import zipfile

import pytest

from scripts import build_launcher, mac_tesseract
from scripts.mac_tesseract import Package, read_macho


def macho(loads=(), least=(11, 0), cpu=0x0100000C, old_style=False):
    """The header of a 64-bit Mac file that loads `loads` and accepts macOS `least` or newer."""
    commands = []
    version = least[0] << 16 | least[1] << 8
    commands.append(struct.pack("<4I", 0x24, 16, version, 0) if old_style else struct.pack("<6I", 0x32, 24, 1, version, version, 0))
    for name in loads:
        text = name.encode() + b"\0"
        size = (24 + len(text) + 7) // 8 * 8
        commands.append((struct.pack("<6I", 0xC, size, 24, 0, 0, 0) + text).ljust(size, b"\0"))
    body = b"".join(commands)
    return struct.pack("<8I", 0xFEEDFACF, cpu, 0, 6, len(commands), len(body), 0, 0) + body


def conda(files, links=(), licences=()):
    """A package in conda's format: a zip with the files and the licences in two packed archives."""
    zstandard = pytest.importorskip("zstandard")

    def packed(entries, links=()):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w") as tar:
            for name, data in entries:
                member = tarfile.TarInfo(name)
                member.size = len(data)
                tar.addfile(member, io.BytesIO(data))
            for name, target in links:
                member = tarfile.TarInfo(name)
                member.type, member.linkname = tarfile.SYMTYPE, target
                tar.addfile(member)
        return zstandard.ZstdCompressor().compress(out.getvalue())

    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("metadata.json", "{}")
        z.writestr("pkg-x-1-0.tar.zst", packed(files, links))
        z.writestr("info-x-1-0.tar.zst", packed([(f"info/licenses/{n}", b"terms") for n in licences]))
    return out.getvalue()


def test_d57_the_oldest_macos_and_the_libraries_are_read_from_a_file():
    found = read_macho(macho(["@rpath/libfoo.1.dylib", "/usr/lib/libSystem.B.dylib"], (14, 2)))
    assert found.least_macos == (14, 2) and found.loads == ("@rpath/libfoo.1.dylib", "/usr/lib/libSystem.B.dylib")
    assert read_macho(macho(least=(10, 15), old_style=True)).least_macos == (10, 15)
    assert read_macho(b"%PDF-1.7 not a program") is None and read_macho(b"") is None
    both = struct.pack(">2I", 0xCAFEBABE, 2) + struct.pack(">5I", 0x01000007, 3, 4096, 400, 12) + struct.pack(">5I", 0x0100000C, 0, 8192, 400, 12)
    both = both.ljust(4096, b"\0") + macho(least=(26, 0), cpu=0x01000007).ljust(4096, b"\0") + macho(least=(12, 0))
    assert read_macho(both).least_macos == (12, 0)              # the Apple silicon half


def test_d57_a_java_class_file_is_no_program():
    """It starts with the same four bytes as a program for two processors."""
    assert read_macho(struct.pack(">2I", 0xCAFEBABE, 65) + b"\0" * 64) is None


@pytest.fixture
def packages(tmp_path, monkeypatch):
    """Two packages: the program with its data, and a library that itself needs a second one kept under a link."""
    program = conda([("bin/tesseract", macho(["@rpath/liba.1.dylib", "/usr/lib/libSystem.B.dylib"])), ("bin/text2image", b"training"),
                     ("share/tessdata/eng.traineddata", b"eng"), ("share/tessdata/deu.traineddata", b"deu"), ("share/tessdata/osd.traineddata", b"osd"),
                     ("share/tessdata/configs/tsv", b"tsv")], licences=["LICENSE"])
    library = conda([("lib/liba.1.dylib", macho(["@rpath/libb.2.dylib"])), ("lib/libb.2.4.dylib", macho()), ("lib/libunused.dylib", macho())],
                    links=[("lib/libb.2.dylib", "libb.2.4.dylib")], licences=["COPYING"])
    served = {"https://conda.example/one.conda": program, "https://conda.example/two.conda": library}
    monkeypatch.setattr(mac_tesseract, "_download", lambda url: served[url])
    return [Package("tesseract", "5.5.6", "https://conda.example/one.conda", hashlib.sha256(program).hexdigest(), "Apache-2.0"),
            Package("liba", "1", "https://conda.example/two.conda", hashlib.sha256(library).hexdigest(), "MIT")]


def test_d57_the_folder_holds_what_the_program_loads_and_nothing_else(tmp_path, packages):
    folder = mac_tesseract.assemble(packages, tmp_path / "tesseract")
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())
    assert names == ["NOTICE.txt", "lib/liba.1.dylib", "lib/libb.2.dylib", "licences/liba-COPYING.txt", "licences/tesseract-LICENSE.txt",
                     "tessdata/configs/tsv", "tessdata/eng.traineddata", "tessdata/osd.traineddata", "tesseract"]
    assert not any(p.is_symlink() for p in folder.rglob("*"))
    assert "liba 1 (MIT)" in (folder / "NOTICE.txt").read_text(encoding="utf-8")


def test_d57_a_changed_package_is_refused(tmp_path, packages):
    changed = [packages[0], Package("liba", "1", packages[1].url, "0" * 64, "MIT")]
    with pytest.raises(SystemExit, match="liba"):
        mac_tesseract.assemble(changed, tmp_path / "tesseract")


def test_d57_a_missing_library_is_refused(tmp_path, packages):
    with pytest.raises(SystemExit, match="liba.1.dylib"):
        mac_tesseract.assemble(packages[:1], tmp_path / "tesseract")


def test_d57_every_package_is_pinned_and_none_is_gpl():
    pinned = mac_tesseract.pinned()
    assert "tesseract" in [p.name for p in pinned] and "libcxx" in [p.name for p in pinned]        # its own C++ library: the system's was too old
    for package in pinned:
        assert package.url.startswith("https://conda.anaconda.org/conda-forge/osx-arm64/") and package.version in package.url
        assert len(package.sha256) == 64 and int(package.sha256, 16)
        assert not package.licence.startswith("GPL") and package.name != "lzo"


# -- the whole app keeps the promise it makes -----------------------------------------------------------------------------
def _app(tmp_path, least):
    app = tmp_path / "ClinicSafeAI.app"
    frameworks = app / "Contents" / "Frameworks"
    frameworks.mkdir(parents=True)
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"LSMinimumSystemVersion": "14.0"}))
    (frameworks / "libold.dylib").write_bytes(macho(least=(11, 0)))
    (frameworks / "libnew.dylib").write_bytes(macho(least=least))
    (frameworks / "notes.txt").write_text("text")
    return app


def test_d57_an_app_with_a_file_for_a_newer_macos_is_refused(tmp_path):
    app = _app(tmp_path, (26, 0))
    assert mac_tesseract.needs_newer_macos(app) == ["Contents/Frameworks/libnew.dylib (macOS 26.0)"]
    with pytest.raises(SystemExit, match="libnew.dylib"):
        build_launcher.check_mac_promise(app)


def test_d57_an_app_that_keeps_its_promise_passes(tmp_path):
    app = _app(tmp_path, (14, 0))
    assert mac_tesseract.needs_newer_macos(app) == []
    build_launcher.check_mac_promise(app)


def test_d57_the_program_and_its_libraries_are_code_and_the_rest_is_data(tmp_path, packages):
    """macOS signs what is in Frameworks as code, so the language data lies in Resources with a link beside the program."""
    folder, app = mac_tesseract.assemble(packages, tmp_path / "tesseract"), _app(tmp_path, (14, 0))
    try:
        inside = build_launcher.place_mac_ocr(folder, app)
    except OSError:
        pytest.skip("this Windows account may not make links")
    assert inside == app / "Contents" / "Frameworks" / "tesseract" / "tesseract"
    assert (inside.parent / "lib" / "libb.2.dylib").is_file() and (inside.parent / "tessdata" / "eng.traineddata").read_bytes() == b"eng"
    assert (inside.parent / "tessdata").is_symlink() and not (app / "Contents" / "Resources" / "tesseract" / "lib").exists()
    assert (app / "Contents" / "Resources" / "tesseract" / "licences").is_dir()


def test_d57_the_workflows_ship_the_pinned_text_recognition():
    for name in ("installers", "desktop"):
        text = (build_launcher.ROOT / ".github" / "workflows" / f"{name}.yml").read_text(encoding="utf-8")
        assert "scripts/mac_tesseract.py" in text and "dylibbundler" not in text and "brew install tesseract" not in text
    assert json.loads(mac_tesseract.PINS.read_text(encoding="utf-8"))


def test_d57_the_downloads_are_read_back_without_lending_the_app_a_reader():
    """The first build of 1.6.0 stopped at its last test: the check of the downloads had used Homebrew's Tesseract."""
    text = (build_launcher.ROOT / ".github" / "workflows" / "installers.yml").read_text(encoding="utf-8")
    steps = [step for step in text.split("\n      - ") if "E2E_APP:" in step]
    assert steps and all("DEID_TESSERACT:" in step and "build/tesseract-macos/tesseract" in step for step in steps)
    harness = (build_launcher.ROOT / "app" / "ui" / "e2e" / "harness.mjs").read_text(encoding="utf-8")
    assert 'if (built && process.platform !== "linux") delete env.DEID_TESSERACT;' in harness
