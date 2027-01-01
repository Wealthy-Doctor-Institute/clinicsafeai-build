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

--from-1-7-1: the app starts with a vault of that version, whose PIN is asked for once and which then gets
a password (F-08; app/ui/e2e/signin.mjs).

--past DAYS: the history starts with an invented month of work (counts and dates only, the same on every
run), for the dashboard (app/ui/e2e/dashboard.mjs) and for pictures of it. --drive-encrypted: the status
answers as on a computer whose drive was confirmed as encrypted.
"""

import argparse
import json
import random
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.engine.auth import new_token  # noqa: E402
from app.engine.main import UI_DIST, create_app, default_registry, serve  # noqa: E402
from deid import models  # noqa: E402
from deid.engine import ClinicPrivacyEngine  # noqa: E402
from deid.vault.access import DesktopVault  # noqa: E402
from deid.vault.keys import MemoryKeyStore  # noqa: E402
from tests.support.vaults import vault_of_1_7_1  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--models", action="store_true", help="use the verified models in DEID_MODELS_DIR")
parser.add_argument("--second-check", action="append", default=[], metavar="WORD",
                    help="a word the second check always reports (test stand-in for a model finding)")
parser.add_argument("--clinic", action="store_true",
                    help="the clinic's server instead (D-62): TLS on this computer, a temporary vault; the start-up line "
                         "also gives its set-up code and check code")
parser.add_argument("--withhold-key", metavar="FILE",
                    help="while FILE exists, the key store answers as if it held nothing (test stand-in)")
parser.add_argument("--past", type=int, default=0, metavar="DAYS", help="start with an invented history")
parser.add_argument("--server-setup", action="store_true",
                    help="Shared files and People can make this computer the clinic's server (D-65): the first try is "
                         "declined, the second starts a server in this process in place of the installed one")
parser.add_argument("--from-1-7-1", action="store_true",
                    help="start with a vault as version 1.7.1 left it: PIN 246813, no password yet")
parser.add_argument("--drive-encrypted", action="store_true", help="answer as on an encrypted drive")
args = parser.parse_args()


def clinic_server(home: Path):
    """A clinic's server of this process on a free port, with a vault in `home`."""
    import os
    import socket

    from app.engine.clinic import start

    os.environ.update(DEID_DEV_MEMORY_KEYSTORE="1", DEID_DEV_ALLOW_UNENCRYPTED_DISK="1")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return start.build_server(home=home, port=port, host="127.0.0.1", rules_only=not args.models).start(), port


def server_setup(home: Path):
    """What the installed app does with Windows (app/launcher/server_setup.py), with a server of this process."""
    import time

    from app.engine.clinic import tls
    from app.launcher.server_setup import COPYING, DONE, STARTING, Answer, ServerSetup

    tries, kept = [], []

    def run(arguments):
        answer = Answer(Path(arguments[-1]))
        tries.append(1)
        time.sleep(1)
        if len(tries) == 1:
            return None
        for step in (COPYING, STARTING) if "install" in arguments else ():
            answer.say(step)
            time.sleep(1)
        if not kept:
            kept.append(clinic_server(home))
        running, port = kept[0]
        code = running.server.files.setup_code
        answer.say(DONE, address=f"localhost:{port}", check_code=tls.check_code(running.server.identity.authority),
                   setup_code=code.read_text().strip() if code.exists() else None)
        return 0

    return ServerSetup(run, available=True)


def serve_clinic() -> None:
    import json

    from app.engine.clinic import tls

    with tempfile.TemporaryDirectory() as home:
        running, port = clinic_server(Path(home) / "server")
        print(json.dumps({"clinicsafeai_engine": {
            "host": "localhost", "port": port, "setup_code": running.server.files.setup_code.read_text().strip(),
            "check_code": tls.check_code(running.server.identity.authority)}}), flush=True)
        running.thread.join()


if args.clinic:
    serve_clinic()
    sys.exit(0)


class WithheldKeyStore(MemoryKeyStore):
    """Nothing that was there is found while the marker file exists; what is written meanwhile is."""

    def __init__(self, marker: str) -> None:
        super().__init__()
        self._marker, self._since = Path(marker), set()

    def set(self, name, value):
        super().set(name, value)
        self._since.add(name) if self._marker.exists() else self._since.discard(name)

    def get(self, name):
        return super().get(name) if name in self._since or not self._marker.exists() else None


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



def past(days: int) -> dict:
    """An invented history of `days` days up to yesterday: a clinic that sends claims sheets and notes."""
    draw = random.Random(64)
    usual = {"xlsx": {"PATIENT": 60, "DATE": 75, "MRN": 55, "HEALTH_PLAN": 40, "PHONE": 22, "ACCOUNT": 12},
             "docx": {"PATIENT": 6, "DOCTOR": 3, "DATE": 7, "MRN": 1, "PHONE": 2, "STREET": 1, "CITY": 1, "PERSON": 1},
             "pdf": {"PATIENT": 8, "DOCTOR": 4, "DATE": 9, "MRN": 2, "HEALTH_PLAN": 1, "HOSPITAL": 2, "ZIP": 1},
             "paste": {"PATIENT": 2, "DATE": 2, "PERSON": 1, "AGE": 1}}
    records, restored = [], []
    for back in range(days, 0, -1):
        day = datetime.now().astimezone().replace(minute=0, second=0, microsecond=0) - timedelta(days=back)
        done = 0
        for n in range(0 if day.weekday() > 4 else draw.choice([1, 2, 2, 3, 4, 5])):
            source = draw.choice(["xlsx", "xlsx", "docx", "docx", "pdf", "paste"])
            found = {c: max(1, round(m * draw.uniform(0.5, 1.6))) for c, m in usual[source].items()}
            saved = draw.random() < 0.8
            done += saved
            at = day.replace(hour=9 + n, minute=draw.randrange(60)).isoformat()
            shown = draw.choice([0, 0, 1, 2])
            records.append({
                "task_id": "T-" + "".join(draw.choice("0123456789ABCDEFGHJKMNPQRSTVWXYZ") for _ in range(8)),
                "created_at": at, "updated_at": at, "source": source, "state": "EXPORTED" if saved else "DISCARDED",
                "gate": "PASS", "entities": sum(found.values()), "by_category": found, "review_open": 0, "kept": shown,
                "removed": draw.choice([0, 1, 1, 3]), "added": draw.choice([0, 0, 0, 1]), "residual": 0,
                "downloads": int(saved), "last_format": {"paste": "txt"}.get(source, source) if saved else None,
                "approved": saved, "engine_version": "1.6.1"})
        if done:
            restored.append({"day": day.date().isoformat(), "answers": max(1, done - 1), "codes": done * 14})
    return {"version": 1, "records": records, "restored": restored}


with tempfile.TemporaryDirectory() as tmp:
    key_store = WithheldKeyStore(args.withhold_key) if args.withhold_key else MemoryKeyStore()
    access = DesktopVault(Path(tmp) / "vault.db", key_store)
    if args.from_1_7_1:
        vault_of_1_7_1(Path(tmp) / "vault.db", key_store, "246813", people=["Mary Johnson"])
    if args.models:
        engine = ClinicPrivacyEngine(vault=access)
    else:
        engine = ClinicPrivacyEngine(vault=access, engines=("rules",), verify_engines=())
    also_report(engine, args.second_check)
    token = new_token()
    options = {} if args.models else {"engines": ("rules",), "verify_engines": ()}
    from app.engine.clinic.connection import Connection  # noqa: E402
    from app.engine.workspace import HistoryStore, PreferencesStore  # noqa: E402

    preferences = PreferencesStore(Path(tmp) / "preferences.json")
    if args.past:
        (Path(tmp) / "history.json").write_text(json.dumps(past(args.past)), encoding="utf-8")
    history = HistoryStore(Path(tmp) / "history.json",
                           retention_days=lambda: preferences.get()["history_retention_days"])
    app = create_app(engine=engine, vault=access, registry=default_registry(), token=token, vault_access=access,
                     models_verified=models.all_verified if args.models else (lambda: False), ui_dir=UI_DIST,
                     history=history, preferences=preferences, connection=Connection(Path(tmp) / "clinic.json"),
                     server_setup=server_setup(Path(tmp) / "server") if args.server_setup else None,
                     drive_encrypted=args.drive_encrypted,
                     lab_engine=lambda: ClinicPrivacyEngine(vault=None, **options))
    try:
        serve(app, token, ui=True, open_browser=False)
    finally:
        access.lock()
