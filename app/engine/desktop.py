"""Building the desktop engine (spec 4.2): used by `python -m app.engine` and by the one-click
launcher (app/launcher), which may not import deid/ or documents/ itself (WORKSTREAMS.md rule 2).

Start-up order, each step failing closed with a plain message (StartError):
1. Full-disk encryption on the drive that holds the vault (R1.6, invariant 4), before any file
   is created. Then the audit file next to the vault (`audit_path()`): the windowed app has no
   console, so its PHI-free audit events are kept there (SEC-3).
2. The operating system key store (Windows Credential Manager, macOS Keychain) for the vault key.
3. The review screen files, when the screen is served.
4. The models, verified against MANIFEST.json before load (invariant 2), then loaded once
   (warm-up) so the first file does not wait. With `wait=False`, for the app window, this step runs
   behind the PIN screen (app/engine/late.py, D-58): `Desktop.wait_ready()` says how it ended, and a
   file added before that waits.

Development and test switches, never for a physician's computer: a packaged app honours them only
in the build workflow (CI=true; deid.models.dev_switch):
DEID_DEV_ALLOW_UNENCRYPTED_DISK=1 (app/engine/disk.py), DEID_DEV_MEMORY_KEYSTORE=1 (vault key in
memory, lost when the app stops), and rules_only=True, which is honoured only together with
DEID_DEV_UNVERIFIED_MODELS=1.
"""

from __future__ import annotations

import gc
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import disk, launch
from .auth import new_token
from .late import EngineNotReady, LateEngine

MEMORY_KEYSTORE = "DEID_DEV_MEMORY_KEYSTORE"
UNVERIFIED_MODELS = "DEID_DEV_UNVERIFIED_MODELS"

_KEY_STORE_MESSAGE = ("ClinicSafeAI can't start: this computer's password store ({store}) is not available, "
                      "and the key that protects your records is kept there. Sign in to your own user account "
                      "and open ClinicSafeAI again, or ask your IT support.")
_UI_MESSAGE = ("ClinicSafeAI can't start: the review screen is missing from this copy of the app. "
               "Install ClinicSafeAI again, or ask your IT support.")
_MODELS_MESSAGE = ("ClinicSafeAI can't start: the checking models are missing or have changed, so they "
                   "cannot be trusted. Put the \"models\" folder that came with ClinicSafeAI next to the app "
                   "and open it again, or ask your IT support. Details: {detail}")

# Windows Smart App Control (or another App Control policy) refused a library of the app (D-28).
_BLOCKED_MESSAGE = ("ClinicSafeAI can't start: Windows Smart App Control blocked part of this copy of the app "
                    "because it is not signed. Install the signed ClinicSafeAI from your IT support or WDI. "
                    "Do not turn Smart App Control off for ClinicSafeAI.")
# ERROR_SYSTEM_INTEGRITY_POLICY_VIOLATION and the Smart App Control status codes in Windows messages.
_BLOCKED_SIGNS = ("application control policy", "blocked this file", "smart app control", "0xc0e90002",
                  "0xc0e9000a", "code integrity")


def blocked_by_app_control(exc: BaseException | None) -> bool:
    """Whether a start-up failure is Windows refusing to load an unsigned library."""
    seen = 0
    while exc is not None and seen < 10:
        if getattr(exc, "winerror", None) == 4551:
            return True
        if any(sign in str(exc).casefold() for sign in _BLOCKED_SIGNS):
            return True
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return False


class StartError(Exception):
    """The app does not start. `message` is plain text for the physician; `code` is the exit code."""

    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.message, self.code = message, code


def dev_switch(name: str) -> bool:
    """The development-switch rule (deid.models.dev_switch) for the launcher, which may not import
    deid itself (WORKSTREAMS.md rule 2)."""
    from deid.models import dev_switch as honoured

    return honoured(name)


def _store_name() -> str:
    return {"win32": "Windows Credential Manager", "darwin": "the macOS Keychain"}.get(sys.platform, "the key store")


def check_disk(vault_file: Path) -> bool:
    """R1.6: whether the drive was confirmed as encrypted. With the development override a warning goes to
    stderr and start-up continues, and the answer is False."""
    result = disk.check(vault_file)
    if result.state == "on":
        return True
    if disk.overridden():
        print(f"Development only: {disk.DEV_OVERRIDE}=1, disk encryption not required (state: {result.state}).",
              file=sys.stderr)
        return False
    raise StartError(disk.message(result), 4)


def key_store():
    from deid.vault.keys import KeyStoreUnavailable, MemoryKeyStore, os_key_store

    if dev_switch(MEMORY_KEYSTORE):
        print(f"Development only: {MEMORY_KEYSTORE}=1, the vault key is kept in memory.", file=sys.stderr)
        return MemoryKeyStore()
    try:
        return os_key_store()
    except KeyStoreUnavailable:
        raise StartError(_KEY_STORE_MESSAGE.format(store=_store_name()), 3) from None


def audit_path() -> Path:
    """The audit file, next to the vault in the user's own app-data folder."""
    return launch.vault_path().parent / "audit" / "audit.jsonl"


def open_vault() -> tuple:
    """The vault after the disk check, locked (setup from the terminal uses this too), and whether the
    drive was confirmed as encrypted."""
    from deid.vault.access import DesktopVault

    path = launch.vault_path()
    encrypted = check_disk(path)
    return DesktopVault(path, key_store()), encrypted


@dataclass
class Desktop:
    """A built engine: the web app, the vault and the per-launch token. `start()` serves it on
    127.0.0.1 in a background thread; `stop()` stops serving and locks the vault."""

    app: object
    access: object
    engine: object
    token: str
    server: object = None
    _thread: threading.Thread | None = field(default=None, repr=False)

    def start(self, out=None, ui: bool = True, open_browser: bool = False, timeout: float = 60.0) -> int:
        from .main import serve

        self.server = serve(self.app, self.token, out=out, start=False, ui=ui, open_browser=open_browser)
        self._thread = threading.Thread(target=self.server.run, name="clinicsafeai-engine", daemon=True)
        self._thread.start()
        if not self.server.ready.wait(timeout):
            raise StartError("ClinicSafeAI can't start: the local service did not start. Open it again.", 5)
        return self.server.port

    def wait_ready(self) -> None:
        """Returns once every model is verified and loaded; raises StartError when one cannot be."""
        if not isinstance(self.engine, LateEngine) or not self.engine.started:
            return                               # not started: the app works on the clinic's server (D-62)
        try:
            self.engine.wait(stop=lambda: not self.engine.started)       # the app may join a server meanwhile
        except EngineNotReady:
            raise start_error(self.engine.failure) or self.engine.failure from None

    def url(self) -> str:
        return launch.browser_url(self.server.port, self.token)

    def stop(self) -> None:
        if self.server is not None:
            self.server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)
        self.access.close()


def start_error(exc: BaseException) -> StartError | None:
    """The message for a failure to load the engine, or None for one nobody foresaw."""
    from deid import models

    if isinstance(exc, models.ModelIntegrityError):              # names model files only, no document content
        return StartError(_MODELS_MESSAGE.format(detail=exc), 3)
    if isinstance(exc, (ImportError, OSError)) and blocked_by_app_control(exc):
        return StartError(_BLOCKED_MESSAGE, 6)
    return None


def _unload() -> None:
    """Lets go of the models this process keeps between files. They are verified again before the next load (SEC-2)."""
    from deid import models, pipeline, recognizers

    for kept in (pipeline._analyzer, pipeline._nlp_engine, recognizers._load_gliner2, recognizers._load_gliner):
        kept.cache_clear()
    models.reset()
    gc.collect()                                 # a detector and the calls it shares hold on to each other


def build(*, ui: bool, rules_only: bool = False, warm_up: bool = True, wait: bool = True,
          status: Callable[[str], None] = lambda message: None, server_setup=None) -> Desktop:
    """
    Disk, key store, screen files and models, in that order.

    Args:
        ui (bool): Serve the review screen too.
        rules_only (bool): The rules without the models; development only.
        warm_up (bool): Load the models now, not with the first file.
        wait (bool): Return once the models are loaded; False returns at once and loads them behind
            the screen (`Desktop.wait_ready`).
        status (Callable): Told what is being done, in plain words.
        server_setup (ServerSetup | None): Makes this computer the clinic's server when the screen asks for it
            (app/launcher/server_setup.py); None in a copy that is not installed.

    Raises:
        StartError: The app cannot start on this computer.
    """
    try:
        from deid import audit, models

        from .main import UI_DIST, create_app, default_registry
    except (ImportError, OSError) as exc:
        raise start_error(exc) or exc from None

    status("Checking this computer")
    access, encrypted = open_vault()
    audit.keep_in_file(audit_path())            # the windowed app has no console (SEC-3)
    if ui and not (UI_DIST / "index.html").is_file():
        raise StartError(_UI_MESSAGE, 3)
    options = {}
    if rules_only and dev_switch(UNVERIFIED_MODELS):
        options = {"engines": ("rules",), "verify_engines": ()}

    def load():
        status("Checking the models")
        models.verify_ahead(options.get("engines", ("gliner2", "openmed")))     # on other threads, while the libraries load
        from deid.engine import ClinicPrivacyEngine     # spaCy, torch and the other compiled libraries

        engine = ClinicPrivacyEngine(vault=access, **options)   # verifies every model before load
        if warm_up:
            status("Loading the models (this takes up to a minute)")
            engine.warm_up()
        return engine

    from .clinic.connection import Connection

    connection = Connection(launch.vault_path().parent / "clinic.json")
    if wait and not connection.active:
        try:
            engine = load()
        except Exception as exc:                # noqa: BLE001 - told apart by start_error
            raise start_error(exc) or exc from None
    else:                                       # joined to a clinic's server, which checks the files: no model is loaded here
        engine = LateEngine(load, start=not connection.active, unload=_unload)
    late = isinstance(engine, LateEngine)
    token = new_token()
    from .workspace import HistoryStore, PreferencesStore

    def verified() -> bool:
        return (not late or engine.ready) and models.all_verified()

    def lab_engine():
        from deid.engine import ClinicPrivacyEngine

        if late:
            engine.wait()
        return ClinicPrivacyEngine(vault=None, **options)

    home = launch.vault_path().parent                           # next to the vault; no PHI in either file
    preferences = PreferencesStore(home / "preferences.json")
    history = HistoryStore(home / "history.json",
                           retention_days=lambda: preferences.get()["history_retention_days"])
    app = create_app(engine=engine, vault=access, registry=default_registry(), token=token, vault_access=access,
                     models_verified=verified, ui_dir=UI_DIST if ui else None, history=history,
                     preferences=preferences, connection=connection, server_setup=server_setup, drive_encrypted=encrypted,
                     # Test lab: same detectors (models cached per process), in-memory vault per run
                     lab_engine=lab_engine)
    return Desktop(app=app, access=access, engine=engine, token=token)
