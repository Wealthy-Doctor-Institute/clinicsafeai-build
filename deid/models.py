"""Model integrity and offline enforcement (SEC-1, SEC-2; CLAUDE.md invariant 2).

- Models are loaded only from local directories, never by a Hugging Face repository id.
- Every model is checked against the SHA-256 manifest written by scripts/fetch_models.py
  (`MANIFEST.json` next to the model directories) before it is loaded. A missing manifest, a
  missing or changed file, or a file that is not listed refuses the load.
- The offline switches of the model libraries are set as soon as `deid` is imported, and the
  domain-suffix lookup used by the email and URL recognizers is pinned to its bundled list.

Locations: `DEID_MODELS_DIR` is the bundle directory (`gliner2/`, `openmed/`, `nvidia/`,
`MANIFEST.json`). `DEID_GLINER2_MODEL`, `DEID_OPENMED_MODEL` and `DEID_NVIDIA_MODEL` override one
model directory each; the manifest is then expected in that directory's parent.

Development only: with `DEID_DEV_UNVERIFIED_MODELS=1` the spaCy package may load without a manifest
entry (tests run on a plain checkout). It is recorded as unverified, and `all_verified()` is False.
"""

from __future__ import annotations

import hashlib
import importlib
import importlib.metadata
import importlib.util
import json
import os
import sys
from collections.abc import Iterable
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "OPENMED_OFFLINE": "1",
               "HF_HUB_DISABLE_TELEMETRY": "1"}
MANIFEST_NAME = "MANIFEST.json"
BUILD_LOCK = "_clinicsafeai_build"          # written into the program by scripts/build_launcher.py
_IGNORED_NAMES = {".openmed-integrity.json"}        # written after the manifest; OpenMed verifies it itself
_IGNORED_DIRS = {".cache", "__pycache__"}

_registry: dict[str, dict] = {}
_ahead: dict[str, Future] = {}                      # checks `verify_ahead` has started, by registry key


class ModelIntegrityError(RuntimeError):
    """A model cannot be verified. The engine refuses to load it."""


def packaged() -> bool:
    """Whether this is the built app (PyInstaller sets sys.frozen), not a run from source."""
    return bool(getattr(sys, "frozen", False))


def build_lock(name: str) -> str:
    """A value the build wrote into the app itself, out of reach of what a user can set or lay beside it.

    Args:
        name: "MANIFEST_SHA256" or "DEV_KEY_SHA256".

    Returns:
        The value, or "" when the build wrote none.
    """
    try:
        return str(getattr(importlib.import_module(BUILD_LOCK), name, ""))
    except ImportError:
        return ""


def dev_switch(name: str) -> bool:
    """Whether the development switch `name` (DEID_DEV_*, set to "1") is honoured here. The one
    rule for every switch: DEID_DEV_UNVERIFIED_MODELS (here), DEID_DEV_ALLOW_UNENCRYPTED_DISK and
    DEID_DEV_MEMORY_KEYSTORE (app/engine).

    A packaged app honours a switch only for the checks of the build that made it: CI=true and
    DEID_BUILD_KEY, a random value the build leaves beside its work and never inside the app. On a
    physician's computer no variable turns off model verification, the disk-encryption check or the
    key store."""
    if os.environ.get(name) != "1":
        return False
    if not packaged():
        return True
    given = hashlib.sha256(os.environ.get("DEID_BUILD_KEY", "").encode("utf-8")).hexdigest()
    return os.environ.get("CI") == "true" and given == build_lock("DEV_KEY_SHA256")


def enforce_offline() -> None:
    """Force the offline switches and stop the domain-suffix list from being fetched."""
    os.environ.update(OFFLINE_ENV)
    try:
        import tldextract.tldextract as tld
    except ImportError:
        return
    # The default extractor downloads the public suffix list on first use. Use the copy bundled
    # with the package, with no download and no cache on disk.
    tld.TLD_EXTRACTOR = tld.TLDExtract(suffix_list_urls=(), cache_dir=None, fallback_to_snapshot=True)


def reset() -> None:
    _registry.clear()
    _ahead.clear()


def records() -> list[dict]:
    """Models loaded in this process, for DocumentResult.models and the audit record."""
    return [{"name": r["name"], "revision": r["revision"], "sha256": r["sha256"]} for r in _registry.values()]


def all_verified() -> bool:
    return all(r["verified"] for r in _registry.values())


def model_path(engine: str) -> str:
    """Local directory of a model engine ("gliner2", "openmed", "nvidia")."""
    explicit = os.getenv(f"DEID_{engine.upper()}_MODEL")
    if explicit:
        return explicit
    bundle = os.getenv("DEID_MODELS_DIR")
    if not bundle:
        raise ModelIntegrityError(
            f"no local model directory for {engine}: set DEID_MODELS_DIR to the model bundle")
    return str(Path(bundle) / engine)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return "sha256:" + digest.hexdigest()


def _ignored(relative: Path) -> bool:
    return (relative.name in _IGNORED_NAMES or relative.suffix == ".pyc"
            or bool(_IGNORED_DIRS & set(relative.parts)))


def _entries(manifest: Path) -> list[dict]:
    if not manifest.is_file():
        raise ModelIntegrityError(f"no integrity manifest at {manifest}; refusing to load")
    try:
        data = manifest.read_bytes()
        # The manifest lies beside the models, so a packaged app accepts only the one it was built with.
        if packaged() and hashlib.sha256(data).hexdigest() != build_lock("MANIFEST_SHA256"):
            raise ModelIntegrityError(f"integrity manifest at {manifest} is not the one this app was built with; refusing to load")
        entries = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelIntegrityError(f"integrity manifest at {manifest} cannot be read") from exc
    if not isinstance(entries, list):
        raise ModelIntegrityError(f"integrity manifest at {manifest} has an unexpected format")
    return entries


def _check(root: Path, entry: dict) -> dict:
    """Compare every file under `root` with the manifest entry, several files at a time (reading and
    hashing leave Python free). Returns the registry record."""
    expected: dict[str, str] = entry.get("files") or {}
    if not expected:
        raise ModelIntegrityError(f"integrity manifest lists no files for {root.name}")
    present = {p.relative_to(root).as_posix() for p in root.rglob("*")
               if p.is_file() and not _ignored(p.relative_to(root))}
    missing, extra = sorted(set(expected) - present), sorted(present - set(expected))
    listed = sorted(set(expected) & present)
    with ThreadPoolExecutor(min(4, os.cpu_count() or 1), "clinicsafeai-verify") as pool:
        found = list(pool.map(lambda rel: _sha256(root / rel), listed))
    changed = [rel for rel, digest in zip(listed, found) if digest != expected[rel]]
    if missing or extra or changed:
        raise ModelIntegrityError(
            f"model {root.name} failed its integrity check "
            f"(missing: {missing}, not in manifest: {extra}, changed: {changed}); refusing to load")
    listing = json.dumps(sorted(expected.items()), separators=(",", ":")).encode("utf-8")
    return {"name": entry.get("repo") or root.name, "revision": str(entry.get("revision", "")),
            "sha256": hashlib.sha256(listing).hexdigest(), "verified": True}


def verify_ahead(engines: Iterable[str]) -> None:
    """
    Start checking the models of these engines, and spaCy's, on threads of their own (D-58).

    The check of each file is the same one, and nothing loads before it has passed: `verify_model_dir`
    and `verify_spacy` wait for it and raise what it raised. It only begins while the libraries that
    will read the models are still being imported.

    Args:
        engines (Iterable[str]): Engine names; those without a model directory are passed over.
    """
    checks = {}
    for engine in engines:
        try:
            path = model_path(engine)
        except ModelIntegrityError:              # said by the load, in its own words
            continue
        if Path(path).is_dir():
            checks[f"dir:{Path(path)}"] = (_verified_dir, path)
    checks[f"spacy:{spacy_model()}"] = (_verified_spacy, spacy_model())
    pool = ThreadPoolExecutor(max(1, len(checks)), "clinicsafeai-verify")
    _ahead.clear()                               # an earlier start that failed leaves nothing behind
    for key, (check, name) in checks.items():
        if key not in _registry:
            _ahead[key] = pool.submit(check, name)
    pool.shutdown(wait=False)


def _once(key: str, check, name: str) -> dict:
    if key not in _registry:
        started = _ahead.pop(key, None)
        _registry[key] = check(name) if started is None else started.result()
    return _registry[key]


def spacy_model() -> str:
    """The spaCy model package the engine uses."""
    return os.getenv("DEID_SPACY_MODEL", "en_core_web_lg")


def verify_model_dir(path: str) -> dict:
    """Verify a local model directory before it is loaded. Raises ModelIntegrityError."""
    return _once(f"dir:{Path(path)}", _verified_dir, path)


def _verified_dir(path: str) -> dict:
    root = Path(path)
    if not root.is_dir():
        raise ModelIntegrityError(f"model {path!r} is not a local directory; models are never downloaded")
    entry = next((e for e in _entries(root.parent / MANIFEST_NAME)
                  if isinstance(e, dict) and Path(str(e.get("path", ""))).name == root.name), None)
    if entry is None:
        raise ModelIntegrityError(f"integrity manifest has no entry for {root.name}; refusing to load")
    return _check(root, entry)


@contextmanager
def weights_from_file():
    """
    While a model is built and its verified file read into it, the libraries do not first fill it with
    random numbers: 300 million of them for GLiNER2, three seconds of its load, every one replaced by the
    file's (D-58). For a strict load only, one that raises when the file lacks a weight; GLiNER2's does.
    """
    from transformers.initialization import no_init_weights

    with no_init_weights():
        yield


def _package_dir(name: str) -> Path:
    spec = importlib.util.find_spec(name)
    if spec is None or not spec.submodule_search_locations:
        raise ModelIntegrityError(f"spaCy model package {name} is not installed")
    return Path(list(spec.submodule_search_locations)[0])


def verify_spacy(name: str) -> dict:
    """Verify the installed spaCy model package against the bundle manifest."""
    return _once(f"spacy:{name}", _verified_spacy, name)


def _verified_spacy(name: str) -> dict:
    bundle = os.getenv("DEID_MODELS_DIR")
    entry = None
    if bundle:
        entry = next((e for e in _entries(Path(bundle) / MANIFEST_NAME)
                      if isinstance(e, dict) and e.get("package") == name), None)
    if entry is not None:
        return _check(_package_dir(name), entry)
    if dev_switch("DEID_DEV_UNVERIFIED_MODELS"):
        try:
            version = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            version = ""
        return {"name": f"spacy/{name}", "revision": version, "sha256": "", "verified": False}
    raise ModelIntegrityError(f"no integrity manifest entry for spaCy model {name}; refusing to load")
