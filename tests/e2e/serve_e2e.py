"""Engine for the end-to-end tests of the review screen (app/ui/e2e/*.mjs). Synthetic data only.

Same app as `python -m app.engine --ui`, except that the vault key lives in an in-memory key store
and the vault in a temporary folder, so the tests need no OS key store and leave nothing behind.
The vault starts not set up: the screen sets it up. Runs the rules detector unless --models is
given (with DEID_MODELS_DIR pointing to verified models). Prints the usual one-line handshake.

--second-check WORD makes the second check (and the download re-scan) report WORD wherever it shows,
as OpenMed reported "Heberden" in a synthetic note, so the D-22 path (a kept item the final check
still finds) runs the same way with rules only and with the models.

--withhold-key FILE: while FILE exists the key store answers as if it held nothing, as on a new
computer or on a Mac that did not pass the key on (D-52); once FILE is gone it answers again. The
sign-in test (app/ui/e2e/signin.mjs) makes and removes FILE.
"""

import argparse
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.engine.auth import new_token  # noqa: E402
from app.engine.main import UI_DIST, create_app, default_registry, serve  # noqa: E402
from deid import models  # noqa: E402
from deid.engine import ClinicPrivacyEngine  # noqa: E402
from deid.vault.access import DesktopVault  # noqa: E402
from deid.vault.keys import MemoryKeyStore  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--models", action="store_true", help="use the verified models in DEID_MODELS_DIR")
parser.add_argument("--second-check", action="append", default=[], metavar="WORD",
                    help="a word the second check always reports (test stand-in for a model finding)")
parser.add_argument("--withhold-key", metavar="FILE",
                    help="while FILE exists, the key store answers as if it held nothing (test stand-in)")
args = parser.parse_args()


class WithheldKeyStore(MemoryKeyStore):
    """Reads find nothing while the marker file exists; what is written is kept all the same."""

    def __init__(self, marker: str) -> None:
        super().__init__()
        self._marker = Path(marker)

    def get(self, name):
        return None if self._marker.exists() else super().get(name)


def also_report(engine, words):
    """Wrap the engine's second check so it also reports the given words outside codes."""
    if not words:
        return
    check = engine._deid.residual
    pattern = re.compile(r"\b(?:" + "|".join(map(re.escape, words)) + r")\b")

    def residual(output, protected):
        hits = check(output, protected)
        seen = {(h["start"], h["end"]) for h in hits}
        return hits + [{"entity": "PERSON", "start": m.start(), "end": m.end(), "text": m.group(), "score": 0.6,
                        "verifier": "openmed", "engine": "openmed"}
                       for m in pattern.finditer(output)
                       if (m.start(), m.end()) not in seen and not any(a <= m.start() < b for a, b in protected)]

    engine._deid.residual = residual

with tempfile.TemporaryDirectory() as tmp:
    key_store = WithheldKeyStore(args.withhold_key) if args.withhold_key else MemoryKeyStore()
    access = DesktopVault(Path(tmp) / "vault.db", key_store)
    if args.models:
        engine = ClinicPrivacyEngine(vault=access)
    else:
        engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    also_report(engine, args.second_check)
    token = new_token()
    options = {} if args.models else {"engines": ("rules",), "verify_engines": ()}
    from app.engine.workspace import HistoryStore, PreferencesStore  # noqa: E402

    preferences = PreferencesStore(Path(tmp) / "preferences.json")
    history = HistoryStore(Path(tmp) / "history.json",
                           retention_days=lambda: preferences.get()["history_retention_days"])
    app = create_app(engine=engine, vault=access, registry=default_registry(), token=token, vault_access=access,
                     models_verified=models.all_verified if args.models else (lambda: False), ui_dir=UI_DIST,
                     history=history, preferences=preferences,
                     lab_engine=lambda: ClinicPrivacyEngine(vault=None, **options))
    try:
        serve(app, token, ui=True, open_browser=False)
    finally:
        access.lock()
