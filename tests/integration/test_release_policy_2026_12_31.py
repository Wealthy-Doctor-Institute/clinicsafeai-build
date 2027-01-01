"""What is built is what was tested, and what is installed is what was built (F-23 to F-27, F-42).

These read files of the repository only; no network."""

import json
import re
from pathlib import Path

import pytest
import yaml

from deid import __version__
from scripts import build_launcher

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = sorted((ROOT / ".github" / "workflows").glob("*.yml"))
PIN = re.compile(r"^(\S+?)==([^ ;\\]+)|^(\S+) @ (\S+)")


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def _jobs():
    for path in WORKFLOWS:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in data["jobs"].items():
            yield f"{path.name}:{name}", {**job, "permissions": job.get("permissions", data.get("permissions", {}))}


def _steps():
    return [(name, step) for name, job in _jobs() for step in job["steps"]]


def _name(requirement: str) -> str:
    return re.sub(r"[-_.]+", "-", requirement.split("[")[0]).lower()


def _wanted(path: str) -> dict[str, str]:
    """Name -> version (or URL) of every requirement in a readable file and the files it includes."""
    found = {}
    for raw in _text(path).splitlines():
        line = re.split(r"(?:^|\s)#", raw)[0].strip()
        if line.startswith("-r "):
            found.update(_wanted(line[3:].strip()))
        elif match := PIN.match(line):
            found[_name(match[1] or match[3])] = match[2] or match[4]
    return found


def _locked() -> dict[str, list[tuple[str, int]]]:
    found, name = {}, None
    for line in _text("requirements.lock").splitlines():
        if match := PIN.match(line):
            name = _name(match[1] or match[3])
            found.setdefault(name, []).append((match[2] or match[4], 0))
        elif line.strip().startswith("--hash=sha256:") and name:
            version, count = found[name][-1]
            found[name][-1] = (version, count + 1)
    return found


def test_requirements_are_hashed():
    locked = _locked()
    assert len(locked) > 100 and all(count for entries in locked.values() for _, count in entries)
    for path in ("requirements-dev.txt", "requirements-build.txt"):
        for name, version in _wanted(path).items():
            assert version in [v for v, _ in locked.get(name, [])], f"{path}: {name} {version} not in requirements.lock"
    assert "#sha256=" in _wanted("requirements-dev.txt")["en-core-web-lg"]


def test_the_workflows_install_only_what_is_hashed():
    installs = [line for _, step in _steps() for line in step.get("run", "").splitlines() if "pip install" in line]
    assert installs and all("--require-hashes -r requirements.lock" in line for line in installs), installs


def test_actions_are_pinned_by_commit():
    uses = [line for p in WORKFLOWS for line in p.read_text(encoding="utf-8").splitlines() if re.match(r"\s*(- )?uses:", line)]
    assert uses and all(re.search(r"uses: [\w./-]+@[0-9a-f]{40} +# v\d+\.\d+\.\d+$", line) for line in uses), uses


def test_write_permissions_are_isolated():
    for name, job in _jobs():
        if job["permissions"].get("contents") != "write":
            continue
        for step in job["steps"]:
            assert not re.search(r"\b(pip|npm|npx|choco|pytest)\b", step.get("run", "")), f"{name}: {step.get('name')}"
    writers = {name for name, job in _jobs() if job["permissions"].get("contents") == "write"}
    assert "installers.yml:build" not in writers
    for name, step in _steps():
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step.get("with", {}).get("persist-credentials") is False, name


def test_a_page_release_needs_its_tag_free_or_on_this_commit():
    release = _text(".github/workflows/installers.yml").split("\n  release:\n")[1]
    assert "git/matching-refs/tags/$TAG" in release and '"$at" = "$GITHUB_SHA"' in release


def test_signing_does_not_run_for_feature_branches():
    launcher = yaml.safe_load(_text(".github/workflows/desktop.yml"))["jobs"]["launcher"]
    assert "refs/heads/main" in launcher["env"]["SIGN"] and "workflow_dispatch" in launcher["env"]["SIGN"]
    signing = [s for s in launcher["steps"] if s.get("uses", "").startswith("azure/")]
    assert signing and all("env.SIGN == 'true'" in s["if"] for s in signing)


def test_chocolatey_packages_keep_a_version():
    for _, step in _steps():
        for line in step.get("run", "").splitlines():
            if "choco install" in line:
                assert "--version=" in line, line


def test_windows_bundle_is_hash_pinned(tmp_path):
    pins = json.loads(_text("packaging/windows/tesseract.json"))["files"]
    assert {"tesseract.exe", "tessdata/eng.traineddata", "tessdata/configs/tsv"} <= pins.keys()
    folder = tmp_path / "Tesseract-OCR"
    (folder / "tessdata" / "configs").mkdir(parents=True)
    for name in ("tesseract.exe", "libtesseract-5.dll", "tessdata/eng.traineddata", "tessdata/configs/tsv"):
        (folder / name).write_bytes(b"not the pinned one " + name.encode())
    with pytest.raises(SystemExit, match="tesseract.exe"):
        build_launcher.bundle_tesseract(folder, tmp_path / "out")
    import hashlib

    listed = tmp_path / "pins.json"
    files = {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in folder.rglob("*") if p.is_file()}
    listed.write_text(json.dumps({"files": files}), encoding="utf-8")
    assert build_launcher.bundle_tesseract(folder, tmp_path / "out", pins=listed) == len(files) + 1
    (folder / "libextra.dll").write_bytes(b"planted")
    with pytest.raises(SystemExit, match="libextra.dll"):
        build_launcher.bundle_tesseract(folder, tmp_path / "out", pins=listed)


def test_no_pipe_to_shell():
    for path in (ROOT / "scripts").rglob("*"):
        if path.is_file() and path.suffix in (".sh", ".command", ".ps1", ".cmd", ".py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            assert not re.search(r"(curl|wget)[^\n]*\|[^\n|]*\b(ba|z)?sh\b", text), path.name
    start = _text("scripts/mac_web/Start ClinicSafeAI.command")
    assert re.search(r'UV_INSTALLER_SHA256="[0-9a-f]{64}"', start) and "shasum -a 256 -c" in start


def test_versions_agree():
    assert re.search(r'^version = "([^"]+)"', _text("pyproject.toml"), re.M)[1] == __version__
    assert re.search(r"^ARG APP_VERSION=(\S+)$", _text("Dockerfile"), re.M)[1] == __version__
    for path in (ROOT / "scripts" / "local" / "windows").iterdir():
        named = re.findall(r"ClinicSafeAI(?:-Setup)?-(\d+\.\d+\.\d+)|(?:the|version -ne \")\s*(\d+\.\d+\.\d+)",
                           path.read_text(encoding="utf-8", errors="replace"))
        assert {a or b for a, b in named} <= {__version__}, path.name
    runtime = _wanted("requirements-runtime.txt")
    assert runtime.items() <= _wanted("requirements.txt").items()
