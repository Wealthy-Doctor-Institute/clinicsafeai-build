"""Repository guard tests: import boundaries and network clients. No document content involved.

- WORKSTREAMS.md rule 2: workstream folders never import each other; only app/engine wires them.
- contracts/README.md: contracts is standard-library only.
- SEC-1 (CLAUDE.md invariants 1 and 2): no network client library outside app/engine/updates.py.
"""

import ast
import json
import re
import sys
from pathlib import Path

from deid import __version__

ROOT = Path(__file__).resolve().parents[2]

# Which top-level project packages each folder may import.
ALLOWED_PROJECT_IMPORTS = {
    "contracts": {"contracts"},
    "deid": {"deid", "contracts"},
    "documents": {"documents", "contracts"},
    "app": {"app", "contracts"},
}
PROJECT_PACKAGES = set(ALLOWED_PROJECT_IMPORTS)
WIRING = ROOT / "app" / "engine"                 # may import deid and documents

NETWORK_MODULES = {
    "socket", "ssl", "ftplib", "smtplib", "poplib", "imaplib", "telnetlib", "xmlrpc",
    "http.client", "urllib.request", "urllib3", "requests", "httpx", "aiohttp", "websocket",
    "websockets", "grpc", "boto3", "botocore", "azure", "google.cloud", "huggingface_hub",
    "opentelemetry", "sentry_sdk", "fastapi",        # telemetry, or a framework that bundles it
}
# The files that may hold a network client (SEC-1). network.py connects an app to the clinic's own server and to
# nothing else (D-62).
UPDATES = ROOT / "app" / "engine" / "updates.py"
CLINIC_NETWORK = ROOT / "app" / "engine" / "clinic" / "network.py"


def _imports(path: Path) -> list[tuple[str, int]]:
    """Absolute module names imported anywhere in the file, including inside functions."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            found += [(alias.name, node.lineno) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.module, node.lineno))
            found += [(f"{node.module}.{alias.name}", node.lineno) for alias in node.names]
    return found


def _files(package: str) -> list[Path]:
    return sorted((ROOT / package).rglob("*.py"))


def _is_network(module: str) -> bool:
    return any(module == m or module.startswith(m + ".") for m in NETWORK_MODULES)


def test_workstream_folders_do_not_import_each_other():
    problems = []
    for package, allowed in ALLOWED_PROJECT_IMPORTS.items():
        for path in _files(package):
            permitted = PROJECT_PACKAGES if WIRING in path.parents else allowed
            for module, line in _imports(path):
                top = module.split(".")[0]
                if top in PROJECT_PACKAGES and top not in permitted:
                    problems.append(f"{path.relative_to(ROOT)}:{line} imports {module}")
    assert not problems, "\n".join(problems)


def test_contracts_is_standard_library_only():
    problems = []
    for path in _files("contracts"):
        for module, line in _imports(path):
            top = module.split(".")[0]
            if top != "contracts" and top not in sys.stdlib_module_names:
                problems.append(f"{path.relative_to(ROOT)}:{line} imports {module}")
    assert not problems, "\n".join(problems)


def test_sec1_no_network_library_outside_the_two_files_that_may_connect():
    problems = []
    for package in PROJECT_PACKAGES:
        for path in _files(package):
            if path in (UPDATES, CLINIC_NETWORK):
                continue
            for module, line in _imports(path):
                if _is_network(module):
                    problems.append(f"{path.relative_to(ROOT)}:{line} imports {module}")
    assert not problems, "\n".join(problems)


def test_sec1_only_the_joining_of_a_server_makes_connections():
    """What opens a connection (Link, learn) is used by connection.py alone; the server only asks for
    this computer's own names and address, and takes its port (D-62)."""
    users = {}
    for package in PROJECT_PACKAGES:
        for path in _files(package):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[-1] == "network":
                    users.setdefault(path.name, set()).update(alias.name for alias in node.names)
    assert {name for name, used in users.items() if used & {"Link", "learn"}} == {"connection.py"}
    assert set(users) == {"connection.py", "start.py", "app.py", "server.py"} and users["server.py"] == {"own_address"}


def test_sec1_no_remote_detection_engine():
    """The Azure Health Data Services recognizer sends text to a remote API; it was removed in M1."""
    from deid.pipeline import ENGINES
    from deid.recognizers import ENGINE_BUILDERS

    hits = [f"{p.relative_to(ROOT)}:{line}" for p in _files("deid") for module, line in _imports(p)
            if "ahds" in module.lower()]
    assert not hits, "\n".join(hits)
    assert "ahds" not in ENGINES and "ahds" not in ENGINE_BUILDERS


def test_every_requirement_is_pinned():
    problems = []
    for path in sorted(ROOT.glob("requirements*.txt")):
        for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            line = raw.split("#")[0].strip()
            if line and not line.startswith("-r ") and "==" not in line and " @ " not in line:
                problems.append(f"{path.name}:{n} {line}")
    assert not problems, "\n".join(problems)


def test_model_pins_match_dockerfile():
    pins = json.loads((ROOT / "model_pins.json").read_text(encoding="utf-8"))
    args = dict(re.findall(r"^ARG (\w+)=(\S+)$", (ROOT / "Dockerfile").read_text(encoding="utf-8"), re.M))
    for model, prefix in (("gliner2", "GLINER2"), ("openmed", "OPENMED"), ("nvidia", "NVIDIA")):
        assert re.fullmatch(r"[0-9a-f]{40}", pins[model]["revision"]), model
        assert args[f"{prefix}_REPO"] == pins[model]["repo"]
        assert args[f"{prefix}_REVISION"] == pins[model]["revision"]
    assert args["SPACY_MODEL_VERSION"] == pins["spacy"]["version"]
    assert args["SPACY_WHEEL_URL"] == pins["spacy"]["wheel_url"]
    assert pins["spacy"]["wheel_url"] in (ROOT / "requirements-dev.txt").read_text(encoding="utf-8")


def test_network_matcher_catches_submodules():
    assert _is_network("urllib.request") and _is_network("azure.identity") and _is_network("requests")
    assert not _is_network("urllib.parse") and not _is_network("http") and not _is_network("requests_like")


def test_r1_1_the_install_guide_names_the_version_that_is_built():
    """The guide is copied into every release as it is (installers.yml); on 2026-12-21 it still told
    physicians to open the installer of 1.3.1 (D-56)."""
    guide = (ROOT / "docs" / "install" / "INSTALL.md").read_text(encoding="utf-8")
    named = set(re.findall(r"ClinicSafeAI(?:-Setup)?-(\d+\.\d+\.\d+)", guide))
    assert named == {__version__}


def test_r6_3_the_version_has_its_benchmark_and_release_notes():
    assert (ROOT / "benchmark" / f"{__version__}.json").is_file()       # the report's accuracy evidence
    assert (ROOT / "docs" / "release" / f"v{__version__}.md").is_file()
