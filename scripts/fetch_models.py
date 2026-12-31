"""Download pinned model snapshots into the image at build time.

Models are fetched once, at a fixed commit, into local directories. At runtime the
container sets HF_HUB_OFFLINE=1 and loads from those directories, so the service needs no
outbound internet access and the model cannot change without a new image build.

Usage:
  python scripts/fetch_models.py --out models          # revisions from model_pins.json
  python scripts/fetch_models.py --out /opt/models --gliner2-rev <sha> --openmed-rev <sha> [--nvidia --nvidia-rev <sha>]

The engine then runs with DEID_MODELS_DIR=<out> and verifies every model against MANIFEST.json.
"""

import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import sys
from pathlib import Path

from huggingface_hub import snapshot_download

OPENMED_LIST = ".openmed-integrity.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return "sha256:" + h.hexdigest()


def fetch(repo: str, revision: str, dest: Path) -> dict:
    path = Path(snapshot_download(repo_id=repo, revision=revision, local_dir=str(dest)))
    # Hash every model file (the Hugging Face download cache under .cache is excluded and
    # deleted later in the build), and so is the list for OpenMed that an earlier run of this script wrote there.
    files = {p.relative_to(path).as_posix(): _sha256(p) for p in sorted(path.rglob("*"))
             if p.is_file() and ".cache" not in p.relative_to(path).parts and p.name != OPENMED_LIST}
    return {"repo": repo, "revision": revision, "path": str(dest), "files": files}


def spacy_entry(package: str) -> dict:
    """Manifest entry for the installed spaCy model package, so the engine can verify it before
    load (SEC-2). Compiled files are skipped: they are created at run time."""
    spec = importlib.util.find_spec(package)
    if spec is None or not spec.submodule_search_locations:
        raise SystemExit(f"spaCy model package {package} is not installed")
    root = Path(list(spec.submodule_search_locations)[0])
    files = {p.relative_to(root).as_posix(): _sha256(p) for p in sorted(root.rglob("*"))
             if p.is_file() and p.suffix != ".pyc" and "__pycache__" not in p.relative_to(root).parts}
    return {"repo": f"spacy/{package}", "package": package, "revision": importlib.metadata.version(package),
            "path": str(root), "files": files}


def write_openmed_integrity(entry: dict) -> None:
    """Write the sidecar that OpenMed (3.1.0) verifies before loading a local model directory.

    Format: openmed.model_integrity.v1 as read by openmed.core.model_integrity. With the
    sidecar present, OpenMed hashes every listed file at load time and refuses to load on any
    mismatch; without it, OpenMed only logs "MODEL INTEGRITY NOT VERIFIED".
    """
    records = sorted(entry["files"].items())
    set_digest = "sha256:" + hashlib.sha256(
        json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()
    payload = {
        "schema_version": "openmed.model_integrity.v1",
        "model_id": entry["repo"],
        "reproducibility_hash": set_digest,
        "artifact_root": ".",
        "artifacts": [{"path": k, "sha256": v} for k, v in records],
    }
    Path(entry["path"], OPENMED_LIST).write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")


def check_pinned(entry: dict, pin: dict) -> None:
    """
    Refuses a model whose files are not the ones that were tested (SEC-2, D-71). The manifest alone only says that nothing
    changed after the download.

    Args:
        entry (dict): The manifest entry of what was downloaded.
        pin (dict): The model's entry in model_pins.json, with the SHA-256 of each file.

    Raises:
        SystemExit: When a file is missing, was added or differs, naming it.
    """
    known = pin.get("files")
    if not known or entry["revision"] not in (pin.get("revision"), pin.get("version")):
        print(f"note: {entry['repo']} at {entry['revision']} is not the pinned revision; its files were not compared", file=sys.stderr)
        return
    wrong = sorted(name for name in known.keys() | entry["files"].keys() if known.get(name) != entry["files"].get(name))
    if wrong:
        raise SystemExit(f"{entry['repo']}: these files are not the pinned ones: {', '.join(wrong)}")


PINS_FILE = Path(__file__).resolve().parent.parent / "model_pins.json"


def load_pins(path: Path = PINS_FILE) -> dict:
    """Pinned repos and revisions from model_pins.json; empty when the file is absent
    (the Docker build copies only this script and passes revisions as arguments)."""
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def main() -> None:
    pins = load_pins()

    def pin(model: str, key: str, fallback: str = "") -> str:
        return pins.get(model, {}).get(key, fallback)

    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--gliner2-repo", default=pin("gliner2", "repo", "fastino/gliner2-privacy-filter-PII-multi"))
    ap.add_argument("--gliner2-rev", default=pin("gliner2", "revision"), required=not pin("gliner2", "revision"))
    ap.add_argument("--nvidia", action="store_true")
    ap.add_argument("--nvidia-repo", default=pin("nvidia", "repo", "nvidia/gliner-PII"))
    ap.add_argument("--nvidia-rev", default=pin("nvidia", "revision"))
    ap.add_argument("--openmed-repo", default=pin("openmed", "repo", "OpenMed/OpenMed-PII-SuperClinical-Small-44M-v1"))
    ap.add_argument("--openmed-rev", default=pin("openmed", "revision"),
                    help="commit to pin; empty skips OpenMed")
    ap.add_argument("--spacy-package", default=pin("spacy", "package"),
                    help="installed spaCy model package to add to the manifest; empty skips it")
    a = ap.parse_args()
    out = Path(a.out)
    manifest = [fetch(a.gliner2_repo, a.gliner2_rev, out / "gliner2")]
    if a.nvidia:
        if not a.nvidia_rev:
            raise SystemExit("--nvidia-rev is required when --nvidia is set")
        manifest.append(fetch(a.nvidia_repo, a.nvidia_rev, out / "nvidia"))
    if a.openmed_rev:
        manifest.append(fetch(a.openmed_repo, a.openmed_rev, out / "openmed"))
        write_openmed_integrity(manifest[-1])
    if a.spacy_package:
        manifest.append(spacy_entry(a.spacy_package))
    by_repo = {**{p.get("repo"): p for p in pins.values() if isinstance(p, dict)}, f"spacy/{pin('spacy', 'package')}": pins.get("spacy", {})}
    for entry in manifest:
        check_pinned(entry, by_repo.get(entry["repo"], {}))
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
