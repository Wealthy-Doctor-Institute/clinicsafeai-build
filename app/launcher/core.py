"""One-click launcher (MVP plan: one-click launcher; spec R1.1-R1.3, R1.6; D-35).

By default ClinicSafeAI opens in a window of its own (native.py: WebView2 on Windows, WKWebView on
macOS). `--browser`, or a system without a usable web view, uses the Tk window that opens the
browser (window.py) instead.

Finds the model folder, builds the engine through app.engine.desktop (disk check, key store,
models), serves it on 127.0.0.1 with a per-launch token and opens the browser. The window in
window.py drives the same steps; `--headless` and `--self-test` use them without a window.

The self-test proves a build works on a computer without opening the browser: the engine starts,
the port is bound, and the health route, the review screen and the vault status answer. It calls
the web app in-process (no network library; SEC-1). `--self-test-vault`, for the build workflow
only (it refuses to run unless CI=true), also sets up a vault in CLINICSAFEAI_HOME, unlocks it and
de-identifies one synthetic note, which proves the key store, SQLCipher and the detectors work in
the built app. It is refused on a physician's computer because it would replace the vault key in
the operating system key store.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

from app.engine import launch
from app.engine.desktop import Desktop, StartError, build, dev_switch
from app.launcher.server_setup import ServerSetup
from app.launcher.single import SingleInstance

APP_NAME = "ClinicSafeAI"
SELF_TEST_NOTE = ("Patient: Maria Gonzalez  MRN: 4482913  DOB: 03/14/1961\n"
                  "Seen today for follow-up of seropositive RA. Phone (419) 555-0182.\n").encode("utf-8")
SELF_TEST_PIN, SELF_TEST_PASSWORD = "602914", "self test of this build"
# In the user's own temporary folder: nothing is created next to the saved names before the disk check (R1.6).
INSTANCE_FILE = Path(tempfile.gettempdir()) / "clinicsafeai.lock"
INSTANCE_WAIT_SECONDS = 8.0           # a window just closed is still locking the saved names


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """The folder the physician sees: next to ClinicSafeAI.exe, or the folder holding
    ClinicSafeAI.app on macOS; the repository root when run from source."""
    if not frozen():
        return Path(__file__).resolve().parents[2]
    exe = Path(sys.executable).resolve()
    if sys.platform == "darwin" and exe.parent.name == "MacOS" and exe.parents[2].suffix == ".app":
        return exe.parents[3]
    return exe.parent


def model_candidates() -> list[Path]:
    places = [app_dir() / "models", launch.vault_path().parent / "models"]
    if frozen() and sys.platform == "darwin":
        places.append(Path(sys.executable).resolve().parents[1] / "Resources" / "models")
    return places


def find_models() -> Path | None:
    """The first "models" folder with a MANIFEST.json; from source, DEID_MODELS_DIR when set."""
    explicit = None if frozen() else os.environ.get("DEID_MODELS_DIR")
    if explicit:
        return Path(explicit)
    return next((p for p in model_candidates() if (p / "MANIFEST.json").is_file()), None)


def use_models() -> None:
    """Tells the engine which model folder to load. A packaged app forgets a folder a user named."""
    models = find_models()
    if models is not None:
        os.environ["DEID_MODELS_DIR"] = str(models)
    elif frozen():
        os.environ.pop("DEID_MODELS_DIR", None)


def quiet_streams() -> None:
    """A windowed build has no console: sys.stdout and sys.stderr are None there."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            stream = open(os.devnull, "w", encoding="utf-8")
            setattr(sys, name, stream)
            _PLACEHOLDERS[name] = stream


# The stand-ins quiet_streams() put in place. A stream counts as missing only while its stand-in is
# still the one in use: once anything replaces it (a test's capture, a redirect), that stream is used.
_PLACEHOLDERS: dict[str, object] = {}


def _missing(name: str) -> bool:
    return name in _PLACEHOLDERS and getattr(sys, name) is _PLACEHOLDERS[name]


def _window_pipes():
    """Standard output and input of the engine child: the pipes the window gave it. Where Python
    did not open them (a windowed Windows build), they are opened from the process's own handles."""
    out, inp = sys.stdout, sys.stdin
    if sys.platform == "win32" and (_missing("stdout") or inp is None):
        import ctypes
        import msvcrt

        kernel = ctypes.windll.kernel32
        kernel.GetStdHandle.restype = ctypes.c_void_p
        if _missing("stdout"):
            handle = kernel.GetStdHandle(-11)                  # STD_OUTPUT_HANDLE
            if handle not in (None, 0, ctypes.c_void_p(-1).value):
                out = open(msvcrt.open_osfhandle(handle, os.O_WRONLY), "w", encoding="utf-8", buffering=1)
        if inp is None:
            handle = kernel.GetStdHandle(-10)                  # STD_INPUT_HANDLE
            if handle not in (None, 0, ctypes.c_void_p(-1).value):
                inp = open(msvcrt.open_osfhandle(handle, os.O_RDONLY), "r", encoding="utf-8")
    return out, inp


def prepare(rules_only: bool = False, status=lambda message: None, wait: bool = True) -> Desktop:
    """Everything up to a built engine; raises StartError with a plain message. With `wait` False the
    models are still being loaded when it returns (app/engine/late.py)."""
    use_models()
    return build(ui=True, rules_only=rules_only, status=status, wait=wait, server_setup=ServerSetup())


def _until_closed(pipe) -> None:
    """Returns when the window has closed its end of the pipe; nothing is ever sent through it.

    On Windows the pipe is looked at four times a second instead of read. While a read waits there, Windows
    holds back every other question about the same pipe, and some libraries ask one as they load (what
    kind of file standard input is). The models load while this waits (D-58), so with a read they never
    finished: the window stayed at its first screen and gave up after ten minutes (found by the first
    Windows build of 1.6.0).

    Args:
        pipe: Standard input of the engine child, or None when it has none.
    """
    try:
        if sys.platform != "win32":
            while pipe is not None and pipe.read(65536):
                pass
            return
        import ctypes
        import msvcrt

        look = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
        look.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        waiting = ctypes.c_ulong()
        while pipe is not None and look(msvcrt.get_osfhandle(pipe.fileno()), None, 0, None, ctypes.byref(waiting), None):
            if waiting.value:
                os.read(pipe.fileno(), waiting.value)
            time.sleep(0.25)
    except (OSError, ValueError):
        pass


# --- in-process calls for the self-test (no sockets) -------------------------------------------

def call(app, method: str, path: str, token: str | None = None, body: bytes = b"",
         content_type: str | None = None) -> tuple[int, bytes]:
    headers = [(b"host", b"127.0.0.1")]
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode()))
    if content_type:
        headers.append((b"content-type", content_type.encode()))
    headers.append((b"content-length", str(len(body)).encode()))
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
             "scheme": "http", "path": path, "raw_path": path.encode(), "root_path": "", "query_string": b"",
             "headers": headers, "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
    sent = {"status": 0, "body": b""}
    chunks = [{"type": "http.request", "body": body, "more_body": False}]

    async def receive():
        if chunks:
            return chunks.pop(0)
        await asyncio.Event().wait()          # the client stays connected until the answer is sent
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]
        elif message["type"] == "http.response.body":
            sent["body"] += message.get("body", b"")

    asyncio.run(app(scope, receive, send))
    return sent["status"], sent["body"]


def _json(app, method, path, token=None, payload=None) -> tuple[int, dict]:
    body = json.dumps(payload).encode() if payload is not None else b""
    status, raw = call(app, method, path, token, body, "application/json" if payload is not None else None)
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {}


def self_test(desk: Desktop, vault: bool, out, require_text_recognition: bool = False) -> bool:
    checks: list[tuple[str, bool]] = []
    status, health = _json(desk.app, "GET", "/v1/health", desk.token)
    checks.append(("health", status == 200 and health.get("status") in ("ok", "degraded")))
    development = dev_switch("DEID_DEV_UNVERIFIED_MODELS")
    checks.append(("models verified" if health.get("models_verified") else "models not verified (development)",
                   bool(health.get("models_verified")) or development))
    # Reported, not required: without it pictures and scanned pages can't be read (D-32). A build
    # that bundles it (scripts/build_launcher.py --tesseract) is checked with --require-text-recognition.
    reads = bool(health.get("text_recognition"))
    checks.append(("text recognition" if reads else "text recognition not installed (pictures are not read)",
                   reads or not require_text_recognition))
    status, page = call(desk.app, "GET", "/")
    checks.append(("review screen", status == 200 and b'id="root"' in page))
    status, state = _json(desk.app, "GET", "/v1/vault", desk.token)
    checks.append(("vault status", status == 200 and "state" in state))
    if vault:
        checks += _vault_round_trip(desk)
    for name, ok in checks:
        print(f"{'ok  ' if ok else 'FAIL'} {name}", file=out)
    return all(ok for _, ok in checks)


def _vault_round_trip(desk: Desktop) -> list[tuple[str, bool]]:
    app, token = desk.app, desk.token
    status, answer = _json(app, "POST", "/v1/vault/setup", token,
                           {"password": SELF_TEST_PASSWORD, "pin": SELF_TEST_PIN, "retention_days": 30})
    out = [("vault set up (key store, SQLCipher)", status in (200, 201) and bool(answer.get("recovery_passphrase")))]
    out.append(("vault lock", _json(app, "POST", "/v1/vault/lock", token, {})[0] in (200, 204)))
    out.append(("vault unlock with the PIN", _json(app, "POST", "/v1/vault/unlock", token, {"pin": SELF_TEST_PIN})[0] == 200))
    desk.access.close()                                   # the key leaves the memory, as when the app is closed
    out.append(("the PIN alone does not open it", _json(app, "POST", "/v1/vault/unlock", token, {"pin": SELF_TEST_PIN})[0] == 423))
    out.append(("vault sign-in with the password",
                _json(app, "POST", "/v1/vault/sign-in", token, {"password": SELF_TEST_PASSWORD})[0] == 200))
    boundary = "clinicsafeai-self-test"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"note.txt\"\r\n"
            f"Content-Type: text/plain\r\n\r\n").encode() + SELF_TEST_NOTE + f"\r\n--{boundary}--\r\n".encode()
    status, raw = call(app, "POST", "/v1/jobs", token, body, f"multipart/form-data; boundary={boundary}")
    job = json.loads(raw or b"{}") if status in (200, 201, 202) else {}
    job_id = job.get("job_id", "")
    for _ in range(600):                                  # in case processing is still running
        if job.get("state") != "DRAFT":
            break
        time.sleep(0.2)
        job = _json(app, "GET", f"/v1/jobs/{job_id}", token)[1]
    status, raw = call(app, "GET", f"/v1/jobs/{job_id}/view", token)
    units = json.loads(raw or b"[]") if status == 200 else []
    units = units.get("units", []) if isinstance(units, dict) else units
    shared = "".join(u.get("redacted", "") for u in units)
    out.append(("synthetic note de-identified", status == 200 and bool(shared)
                and "Gonzalez" not in shared and "4482913" not in shared and "555-0182" not in shared))
    call(app, "DELETE", f"/v1/jobs/{job_id}", token)
    return out


def _arguments(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog=APP_NAME, description="ClinicSafeAI one-click launcher")
    parser.add_argument("--headless", action="store_true", help="no window: print the address and serve until stopped")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    parser.add_argument("--browser", action="store_true", help="open in the web browser instead of the app window")
    parser.add_argument("--self-test-window", action="store_true",
                        help="open the app window, check that it shows the review screen, then close")
    # Build workflow only (CI=true): with --self-test-window, work at the clinic's server the invitation in FILE is for.
    parser.add_argument("--invitation", metavar="FILE", help=argparse.SUPPRESS)
    parser.add_argument("--self-test", action="store_true", help="start, check the engine and the screen, then stop")
    parser.add_argument("--self-test-vault", action="store_true",
                        help="build workflow only (CI=true): also set up a vault and de-identify a synthetic note")
    parser.add_argument("--require-text-recognition", action="store_true",
                        help="with --self-test: fail when Tesseract is not found (a build that bundles it)")
    parser.add_argument("--report", metavar="FILE",
                        help="with --self-test: also write the check lines to FILE (a windowed build has no console)")
    parser.add_argument("--close-after", type=float, metavar="SECONDS", help=argparse.SUPPRESS)  # build workflow
    # Build workflow only (CI=true): with --headless, write the start-up line (port and per-launch
    # token) to FILE, because a windowed Windows build has no console for the end-to-end tests to read.
    parser.add_argument("--handshake-file", metavar="FILE", help=argparse.SUPPRESS)
    # The app window starts the engine as a second copy of the app (app/launcher/engine_process.py,
    # D-40): status and the start-up line go to the window through standard output.
    parser.add_argument("--engine-child", action="store_true", help=argparse.SUPPRESS)
    # The clinic's server on this computer (app/launcher/clinic_server.py, D-62; docs/install/SERVER.md).
    parser.add_argument("--clinic-server", choices=["install", "remove", "recover", "start-again", "code", "run"],
                        help="make this computer the clinic's server, undo that, or put a moved server's key back")
    # The app's own screen started the set-up (app/launcher/server_setup.py, D-65): each step goes to FILE, no window opens.
    parser.add_argument("--answer", metavar="FILE", help=argparse.SUPPRESS)
    parser.add_argument("--yes", action="store_true", help="with --clinic-server install or start-again: do not ask first")
    parser.add_argument("--rules-only", action="store_true",
                        help="development only, with DEID_DEV_UNVERIFIED_MODELS=1: rules without the models")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    quiet_streams()
    args = _arguments(argv)
    if args.clinic_server:
        return run_clinic_server(args)
    if args.self_test_window:
        from app.launcher import native
        report = _Both(args.report)
        if not native.available():
            print("FAIL native window: pywebview is not available", file=report)
            return 1
        try:
            # In the build workflow the check also takes a synthetic note through the screen in
            # the window, which sets up records: never on a physician's computer.
            return native.run_native(rules_only=args.rules_only, self_test=True, report=report,
                                     flow=os.environ.get("CI") == "true",
                                     invitation=Path(args.invitation).read_text(encoding="utf-8") if args.invitation else None)
        except RuntimeError as exc:
            print(f"FAIL native window: the web view did not start ({exc})", file=report)
            return 1
    if args.engine_child:
        return run_engine_child(args)
    if args.self_test or args.self_test_vault:
        return run_self_test(args)
    if args.headless:
        return run_headless(args)
    if not args.browser and not args.no_browser and os.environ.get("CLINICSAFEAI_BROWSER") != "1":
        # The app is its own window (R1.1, D-40). If the window cannot start, the doctor is told
        # so plainly: the review screen is never moved into a web browser behind their back.
        from app.launcher import native
        if native.available():
            place = SingleInstance(INSTANCE_FILE)
            if not place.acquire(INSTANCE_WAIT_SECONDS):
                show_window_problem(_ALREADY_OPEN)
                return 8
            try:
                return native.run_native(rules_only=args.rules_only, close_after=args.close_after)
            except RuntimeError:
                pass
            finally:
                place.release()
        show_window_problem(_WINDOW_PROBLEM)
        return 7
    # Developers only: --browser (or CLINICSAFEAI_BROWSER=1) serves the screen to a web browser.
    from app.launcher.window import run_window
    return run_window(rules_only=args.rules_only, open_browser=not args.no_browser, close_after=args.close_after)


def run_clinic_server(args) -> int:
    from app.launcher import clinic_server
    from app.launcher.server_setup import Answer

    if args.clinic_server == "run":
        use_models()
        return clinic_server.serve(args.rules_only)
    report = _Both(args.report or args.answer and os.devnull) if args.report or args.answer else None
    answer = Answer(Path(args.answer) if args.answer else None)
    if args.clinic_server == "install":
        return clinic_server.install(app_dir(), args.yes, report, answer)
    if args.clinic_server == "code":
        return clinic_server.show_code(report, answer)
    if args.clinic_server == "start-again":
        return clinic_server.start_again(app_dir(), args.yes, report)
    return clinic_server.remove(report) if args.clinic_server == "remove" else clinic_server.recover(app_dir(), report)


_ALREADY_OPEN = ("ClinicSafeAI is already open, or is still starting or closing. Look for its window among your open "
                 "windows, or wait a moment and open it again.")
_WINDOW_PROBLEM = ("ClinicSafeAI can't open its window on this computer. On Windows it needs Microsoft Edge "
                   "WebView2, which comes with Windows 10 and 11: run Windows Update, then open ClinicSafeAI "
                   "again. If it still does not open, ask your IT support.")


def show_window_problem(message: str) -> None:
    """A plain message box (Tk, which comes with the app), or the console when there is none."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror(APP_NAME, message, parent=root)
        root.destroy()
    except Exception:                                   # noqa: BLE001 - no display: the console instead
        print(message, file=sys.stderr)


def run_engine_child(args) -> int:
    """The engine for the app window (app/launcher/engine_process.py, D-40). Writes JSON lines to
    standard output, a pipe only the window reads, then serves until standard input closes, which
    happens when the window lets go or its process is gone; then it stops and locks the vault."""
    out, inp = _window_pipes()
    writing = threading.Lock()

    def say(kind: str, value) -> None:
        with writing:
            out.write(json.dumps({kind: value}) + "\n")
            out.flush()

    def refused(exc: Exception) -> int:
        """Tells the window why the app cannot go on. Returns the exit code."""
        code, message = (exc.code, exc.message) if isinstance(exc, StartError) else (
            1, f"ClinicSafeAI can't start because of an unexpected problem ({type(exc).__name__}). Open it again, "
               "or ask your IT support.")                       # the type only, never a value
        say("clinicsafeai_error", {"code": code, "message": message})
        return code

    say("clinicsafeai_status", "Starting")                     # before anything is loaded
    try:
        desk = prepare(rules_only=args.rules_only, status=lambda message: say("clinicsafeai_status", message), wait=False)
        desk.start(out=out, ui=True, open_browser=False)       # the start-up line: port and token
    except Exception as exc:                                    # noqa: BLE001
        return refused(exc)

    def report() -> None:                                       # the PIN screen shows while the models load (D-58)
        try:
            desk.wait_ready()
        except Exception as exc:                                # noqa: BLE001
            refused(exc)                                        # the window shows it and lets this process go
        else:
            say("clinicsafeai_ready", True)

    threading.Thread(target=report, name="clinicsafeai-ready", daemon=True).start()
    try:
        _until_closed(inp)
    finally:
        desk.stop()
    return 0


def run_headless(args) -> int:
    out = None
    if args.handshake_file:
        if os.environ.get("CI") != "true":
            print("--handshake-file runs only in the build workflow (CI=true): it writes the launch token to a file.",
                  file=sys.stderr)
            return 2
        out = open(args.handshake_file, "w", encoding="utf-8")
    try:
        desk = prepare(rules_only=args.rules_only, status=lambda m: print(m + "...", file=sys.stderr, flush=True))
        desk.start(out=out, ui=True, open_browser=not args.no_browser)
    except StartError as exc:
        print(exc.message, file=sys.stderr)
        return exc.code
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    finally:
        desk.stop()


class _Both:
    """Writes the self-test lines to stderr and, with --report, to a file (no token, no content)."""

    def __init__(self, path: str | None):
        self._file = open(path, "w", encoding="utf-8") if path else None

    def write(self, text: str) -> None:
        sys.stderr.write(text)
        if self._file:
            self._file.write(text)
            self._file.flush()

    def flush(self) -> None:
        sys.stderr.flush()


def run_self_test(args) -> int:
    report = _Both(args.report)
    if args.self_test_vault and os.environ.get("CI") != "true":
        print("--self-test-vault runs only in the build workflow (CI=true): it would replace the vault key "
              "in this computer's key store.", file=report)
        return 2
    started = time.monotonic()
    try:
        desk = prepare(rules_only=args.rules_only)
        port = desk.start(out=open(os.devnull, "w", encoding="utf-8"), ui=False, open_browser=False)  # no address
    except StartError as exc:
        print(f"FAIL start: {exc.message}", file=report)
        return exc.code
    except Exception as exc:                                  # noqa: BLE001 - the type only, never a value
        print(f"FAIL start: unexpected {type(exc).__name__}", file=report)
        return 1
    try:
        print(f"ok   started on 127.0.0.1 port {port} in {time.monotonic() - started:.0f} s", file=report)
        return 0 if self_test(desk, args.self_test_vault, report, args.require_text_recognition) else 1
    finally:
        desk.stop()
