"""Engine for the end-to-end test of the review screen (app/ui/e2e/flow.mjs). Synthetic data only.

Same app as `python -m app.engine --ui`, except that the vault key lives in an in-memory key store
and the vault in a temporary folder, so the test needs no OS key store and leaves nothing behind.
Runs the rules detector unless DEID_MODELS_DIR points to verified models and --models is given.
Prints the usual one-line handshake on stdout.
"""

import argparse
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.engine import launch  # noqa: E402
from app.engine.auth import new_token  # noqa: E402
from app.engine.main import UI_DIST, create_app, default_registry, serve  # noqa: E402
from deid.engine import ClinicPrivacyEngine  # noqa: E402
from deid.vault.keys import MemoryKeyStore  # noqa: E402

PIN = "246813"

parser = argparse.ArgumentParser()
parser.add_argument("--models", action="store_true", help="use the verified models in DEID_MODELS_DIR")
args = parser.parse_args()

with tempfile.TemporaryDirectory() as tmp:
    store, path = MemoryKeyStore(), Path(tmp) / "vault.db"
    answers = iter([PIN, PIN, "30"])
    launch.setup(path, store, ask=lambda prompt, secret: next(answers), out=sys.stderr)
    vault, pin_check = launch.unlock(path, store, ask=lambda prompt, secret: PIN, out=sys.stderr)
    if args.models:
        engine = ClinicPrivacyEngine(vault=vault)
    else:
        engine = ClinicPrivacyEngine(vault=vault, engines=("rules",), verify_engines=())
    token = new_token()
    from deid import models
    app = create_app(engine=engine, vault=vault, registry=default_registry(), token=token, pin_check=pin_check,
                     models_verified=models.all_verified if args.models else (lambda: False), ui_dir=UI_DIST)
    try:
        serve(app, token, ui=True, open_browser=False)
    finally:
        vault.close()
