"""The Docker build context holds only what the image needs (2026-11-21 review, finding 11).
Harmless fixture files with the names of secrets, vaults and exports are placed in a copy of the
project; a throwaway build lists what the builder received. Needs a running Docker engine."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = [".env", ".env.local", "deid/.env", "clinic.vault", "deid/vault.db", "audit.jsonl",
            "exports/claims.csv", "real_data/note.txt", "samples/patients.sqlite", "keys/server.key",
            "deid/signing.pem", "app/engine/desktop.py", "tests/test_x.py", "documents/x.py"]
NEEDED = ["requirements-runtime.txt", "scripts/fetch_models.py", ".streamlit/config.toml", "contracts/__init__.py",
          "deid/__init__.py", "streamlit_app.py", "docs/how_it_works.md", "reports/benchmark_synthetic.md"]


def _docker() -> bool:
    """A running engine for Linux images: the Dockerfile builds one, and 'docker build -o' needs
    BuildKit. GitHub's Windows machines run Docker for Windows containers, without either."""
    if shutil.which("docker") is None:
        return False
    try:
        info = subprocess.run(["docker", "info", "--format", "{{.OSType}}"], capture_output=True, text=True, timeout=30)
    except (subprocess.TimeoutExpired, OSError):
        return False                # a Docker engine that does not answer (GitHub's Windows machine, 2026-12-12)
    return info.returncode == 0 and info.stdout.strip() == "linux"


@pytest.mark.skipif(not _docker(), reason="no running Docker engine for Linux images")
def test_the_build_context_holds_only_the_files_the_image_copies(tmp_path):
    ctx = tmp_path / "ctx"
    shutil.copytree(ROOT, ctx, ignore=shutil.ignore_patterns(".git", ".venv", "node_modules", "models", ".cache"))
    for name in FIXTURES:
        (ctx / name).parent.mkdir(parents=True, exist_ok=True)
        (ctx / name).write_text("synthetic fixture\n")
    listing = tmp_path / "list.Dockerfile"            # copies the whole context out, nothing pulled
    listing.write_text("FROM scratch\nCOPY . /\n")
    out = tmp_path / "received"
    run = subprocess.run(["docker", "build", "--no-cache", "-f", str(listing), "-o", f"type=local,dest={out}", str(ctx)],
                         capture_output=True, text=True, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    received = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert not [f for f in FIXTURES if f in received]
    assert not [f for f in NEEDED if f not in received]
    # Every source the Dockerfile copies from the context is in it.
    for line in (ROOT / "Dockerfile").read_text().splitlines():
        words = line.split()
        if words[:1] == ["COPY"] and not any(w.startswith("--from") for w in words):
            for source in [w for w in words[1:-1] if not w.startswith("--")]:
                assert any(f == source or f.startswith(source.rstrip("/") + "/") for f in received), source
