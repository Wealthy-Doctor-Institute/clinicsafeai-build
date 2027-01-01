"""Starting the clinic's server (R1.3, R1.6, SEC-2, SEC-4, SEC-9, D-62).

    python -m app.engine clinic          # serves https://<this computer>:8443 until stopped

The order is that of the desktop app (app/engine/desktop.py), each step failing closed with a plain message:
the disk's encryption, the key store of the account the server runs under, the vault, the screen files, the
models. The server answers at once; a file added while the models load waits for them.
"""

from __future__ import annotations

import itertools
import os
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import uvicorn

from .. import disk, launch
from ..desktop import MEMORY_KEYSTORE, UNVERIFIED_MODELS, StartError, dev_switch, key_store, start_error
from ..late import LateEngine
from . import tls
from .app import create_clinic_app
from .network import PORT, own_hosts, take_port
from .server import ClinicServer, ServerFiles
from .sessions import SessionLimits

HOME = "CLINICSAFEAI_SERVER_HOME"
RECOVERY_FILE = "recovery.txt"
AGAIN_FILE = "start-again.txt"
_NO_KEY = ("The clinic's saved names are here, but this computer holds no key to them. The recovery passphrase opens them: "
           "see the server guide, Moving the server.")
_MISSING = ("The clinic's saved names are missing from {folder}. Nothing was changed. Put the newest copy from the "
            "backup folder back in their place (Moving the server, in the server guide), then start the server again. If "
            "nothing in them is needed any more: Start again, in the same guide.")
_FULL = ("The disk that holds {folder} is full, so the clinic's saved names could not be opened. Nothing was changed. Make "
         "some room on it, then start the server again.")
_HELD = ("The clinic's saved names in {folder} could not be read: another program uses them, a backup for example. Nothing "
         "was changed. Start the server again when it has ended.")
_NO_MODELS = ("The checking models could not be loaded: no file can be checked until this is solved. Install ClinicSafeAI on "
              "this computer again, then start the server again.")
_WRONG_PASSPHRASE = ("That recovery passphrase does not open this copy of the clinic's saved names. Nothing was changed. "
                     "Please try again.")
_OTHER_VERSION = ("The clinic's saved names were written by another version of ClinicSafeAI. Install the newest version on "
                  "the server.")
_DAMAGED = ("The file with the clinic's saved names in {folder} is damaged. Nothing was changed, and no passphrase is wrong. Put the "
            "newest copy from the backup folder back in its place (Moving the server, in the server guide), then start the "
            "server again.")
_PORT_USED = "ClinicSafeAI's server can't start: another program uses port {port} on this computer."


def server_home() -> Path:
    """Where the server keeps its vault: a folder of the computer, not of one person, on Windows."""
    chosen = os.environ.get(HOME)
    if chosen:
        return Path(chosen)
    if sys.platform == "win32":
        # directly under ProgramData: whoever made a folder between could put another one in this one's place
        return Path(os.environ.get("ProgramData") or r"C:\ProgramData") / "ClinicSafeAI Server"
    return launch.vault_path().parent / "server"


@dataclass
class RunningServer:
    """A server and the thread it runs on."""

    server: ClinicServer
    engine: object
    web: uvicorn.Server
    port: object                                     # the listening socket, taken before anything was written
    thread: threading.Thread | None = None

    def run(self) -> None:
        """Serves until stopped; then everyone is signed out and the vault is closed."""
        try:
            self.web.run(sockets=[self.port])
        finally:
            self.close()

    def close(self) -> None:
        self.port.close()
        self.server.close()

    def start(self, timeout: float = 30.0) -> "RunningServer":
        """Serves on a thread of its own; returns once it answers."""
        self.thread = threading.Thread(target=self.run, name="clinicsafeai-server", daemon=True)
        self.thread.start()
        done = threading.Event()
        while not self.web.started:
            if not self.thread.is_alive() or done.wait(0.05) or (timeout := timeout - 0.05) <= 0:
                raise RuntimeError("the server did not start")
        return self

    def stop(self) -> None:
        self.web.should_exit = True
        if self.thread is not None:
            self.thread.join(timeout=15)


def _passphrase(files: ServerFiles) -> str | None:
    """The recovery passphrase a person just typed for a copy that was put back (app/launcher/clinic_server.py).
    It crosses to the server's own account in the server's closed folder, and is removed before it is used."""
    waiting = files.home / RECOVERY_FILE
    if not waiting.is_file():
        return None
    text = waiting.read_text(encoding="utf-8")
    waiting.write_text("0" * len(text), encoding="utf-8")
    waiting.unlink()
    return text.strip()


def copy_opens(copy: Path, passphrase: str) -> bool:
    """Whether a recovery passphrase opens a copy of the vault. Changes nothing."""
    from deid.vault.clinic import copy_opens as opens

    return opens(copy, passphrase)


def _start_again(files: ServerFiles, store) -> None:
    """
    An administrator asked for an empty server (app/launcher/clinic_server.py). What was here goes to a folder of its
    own and is deleted by nobody but the clinic; its key is forgotten, so only its recovery passphrase opens it.
    Cut off halfway, the next start does the rest: the request is removed last.
    """
    from deid.vault.clinic import forget_clinic_key

    asked = files.home / AGAIN_FILE
    if not asked.is_file():
        return
    here = [p for p in files.home.iterdir() if p.name in ("backup", "people", "audit") or p.name.startswith("vault")]
    if here:
        aside = next(p for n in itertools.count(1) if not (p := files.home / f"before-{n}").exists())
        aside.mkdir()
        for path in here:
            path.replace(aside / path.name)
    forget_clinic_key(store)
    files.setup_code.unlink(missing_ok=True)
    asked.unlink()


def _vault(files: ServerFiles, store):
    from deid.vault.clinic import VaultMissing, open_clinic_vault, recover_clinic_vault
    from deid.vault.keys import RecoveryFailed, VaultLocked
    from deid.vault.store import VaultDamaged, VaultKeyError, VaultOutOfReach, VaultVersionError

    try:
        _start_again(files, store)
        passphrase = _passphrase(files)
        if passphrase is not None:
            return recover_clinic_vault(files.vault, store, passphrase)
        return open_clinic_vault(files.vault, store)
    except RecoveryFailed:
        raise StartError(_WRONG_PASSPHRASE, 10) from None
    except VaultMissing:
        raise StartError(_MISSING.format(folder=files.home), 10) from None
    except VaultVersionError:
        raise StartError(_OTHER_VERSION, 10) from None
    except VaultDamaged:
        raise StartError(_DAMAGED.format(folder=files.home), 10) from None
    except (VaultLocked, VaultKeyError):
        raise StartError(_NO_KEY, 10) from None
    except VaultOutOfReach as exc:
        raise StartError((_FULL if exc.disk_full else _HELD).format(folder=files.home), 10) from None


def _late_engine(vault, rules_only: bool, status: Callable[[str], None]) -> LateEngine:
    options = {"engines": ("rules",), "verify_engines": ()} if rules_only and dev_switch(UNVERIFIED_MODELS) else {}

    def load():
        from deid import models
        from deid.engine import ClinicPrivacyEngine

        status("Checking the models")
        try:
            models.verify_ahead(options.get("engines", ("gliner2", "openmed")))
            engine = ClinicPrivacyEngine(vault=vault, **options)
            engine.warm_up()
        except Exception as exc:                     # said at once: the server itself goes on, with what needs no model
            known = start_error(exc)
            status(known.message if known else _NO_MODELS)
            raise
        status("Ready")
        return engine

    return LateEngine(load)


def build_server(*, home: Path | None = None, port: int = PORT, host: str = "0.0.0.0", rules_only: bool = False,
                 hosts: list[str] | None = None, limits: SessionLimits = SessionLimits(),
                 status: Callable[[str], None] = lambda message: None) -> RunningServer:
    """
    Everything up to a server that can be started.

    Args:
        home (Path | None): Its folder; None takes the usual one.
        port (int): Where it listens; 0 is refused, because the clinic's computers have to find it again.
        host (str): On which address; every one by default.
        rules_only (bool): The rules without the models; development only.
        hosts (list[str] | None): Names and addresses of this computer; None asks the system.
        limits (SessionLimits): How long a sign-in lasts.
        status (Callable): Told what is being done, in plain words.

    Raises:
        StartError: It cannot start on this computer.
    """
    from deid import __version__, audit, models

    from ..main import UI_DIST, default_registry

    home = home or server_home()
    files = ServerFiles(home, home / "vault.db")
    status("Checking this computer")
    result = disk.check(files.vault)
    if not disk.allowed(result):
        raise StartError(disk.message(result), 4)
    if not (UI_DIST / "index.html").is_file():
        raise StartError("ClinicSafeAI's server can't start: the screen is missing from this copy of the app.", 3)
    try:
        listening = take_port(host, port)
    except OSError:
        raise StartError(_PORT_USED.format(port=port), 9) from None
    try:
        store = key_store()
        vault = _vault(files, store)
        audit.keep_in_file(files.audit)
        engine = _late_engine(vault, rules_only, status)
        server = ClinicServer(vault, store, engine, default_registry(), files, port, __version__, hosts or own_hosts(),
                              models_verified=lambda: engine.ready and models.all_verified(), limits=limits,
                              drive_encrypted=result.state == "on", find_hosts=None if hosts else own_hosts)
        app = create_clinic_app(server, UI_DIST)
        with tls.files(server.identity) as certificate:
            config = uvicorn.Config(app, host=host, port=port, access_log=False, log_level="error", server_header=False,
                                    date_header=False, timeout_graceful_shutdown=5, **certificate)
            config.load()                               # reads the certificate now, before its files are removed
        web = uvicorn.Server(config)

        def new_certificate(identity: tls.Identity) -> None:
            # On the web server's own thread: changed on another one while somebody connects, it can end the process.
            if web.started:
                web.servers[0].get_loop().call_soon_threadsafe(tls.put_in, config.ssl, identity)
            else:
                tls.put_in(config.ssl, identity)

        server.new_certificate = new_certificate
    except BaseException:
        listening.close()
        raise
    return RunningServer(server, engine, web, listening)


def run(port: int = PORT, rules_only: bool = False) -> int:
    """The server as a program: until it is stopped. Returns the exit code."""
    say = lambda message: print(message, file=sys.stderr, flush=True)     # noqa: E731
    try:
        running = build_server(port=port, rules_only=rules_only, status=say)
    except StartError as exc:
        say(exc.message)
        return exc.code
    about = running.server.status()
    say(f"Serving https://{(about['addresses'] or ['localhost'])[0]}:{port}  Check code: {about['check_code']}")
    if not running.server.is_set_up:
        say(f"Set-up code: in {running.server.files.setup_code}")
    running.run()
    return 0 if getattr(running.engine, "failure", None) is None else 3          # the reason was said when it happened


__all__ = ["AGAIN_FILE", "MEMORY_KEYSTORE", "RECOVERY_FILE", "RunningServer", "build_server", "run", "server_home"]
