"""How long the app takes where a physician waits for it (NFR-002, D-58).

    python scripts/bench_app.py                                   # rules only, every file
    DEID_MODELS_DIR=models python scripts/bench_app.py --models   # with the verified models
    python scripts/bench_app.py --files word,sheet:300 --json out.json   # a sheet of 300 rows
    DEID_MODELS_DIR=models python scripts/bench_app.py --models --start   # opening the app only

Goes through the app's own web API in this process, so every time holds the work, the encrypted
vault and the answer the screen gets. The files are synthetic and the same on every run. Each file
is checked, opened, decided, marked, approved, downloaded, restored and closed as on the screen:

    check      from adding the file until it can be reviewed
    open       the review view; `page` is the picture of one page (the mean of the first six)
    decide     one answer on a name, for every place of it; `undo` takes it back
    mark all   one word marked everywhere, and taken back
    each question   the mean of answering every question of the file, one row of the list each
    risk       the re-identification check of a table
    approve    until the file can be downloaded: the download is written and checked
    download   the file's own type; `restore` puts the names back into it
    (each step is also printed as it ends, so a run that is stopped still says what it measured)
    peak       most memory the program used up to then; `closed` is what it holds after the file is gone

Times on a computer that does other work at the same time mean little: run it alone.
"""

from __future__ import annotations

import argparse
import gc
import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PIN, PASSWORD = "602914", "bench of the app"
PAGE = 3000                                       # characters of a page of clinical text (deid/engine.py)


# -- synthetic files -----------------------------------------------------------------------------
def _lines(characters: int, seed: int = 7) -> list[str]:
    """Lines of synthetic notes, about `characters` in all."""
    from deid.synth import SyntheticCorpus

    out, size = [], 0
    for note in SyntheticCorpus(seed).generate(max(4, characters // 600)):
        for line in note.text.splitlines():
            out.append(line)
            size += len(line)
        if size >= characters:
            break
    return out


def note(count: int = 3) -> tuple[str, bytes]:
    from deid.synth_holdout import HoldoutCorpus

    return "note.txt", "\n\n".join(n.text for n in HoldoutCorpus(101).generate(count)).encode("utf-8")


def word(count: int = 20) -> tuple[str, bytes]:
    from tests.fixtures.synthetic.generate import minimal_docx

    return "record.docx", minimal_docx(*[line for line in _lines(count * PAGE - 7000) if line.strip()])


def sheet(count: int = 1500) -> tuple[str, bytes]:
    from tests.fixtures.synthetic import generate as g

    from deid.synth_holdout import HoldoutCorpus

    source = HoldoutCorpus(7)
    comments = ["Called {0} about the refill.", "Seen with her daughter; {0} will call back on {1}.",
                "No concerns today.", "Referred to {2} for imaging.", "Weight stable, labs weekly.",
                "Left a message for {0} at {3}."]
    header = ["Patient name", "MRN", "DOB", "Phone", "Status", "Weight", "Comments"]
    cells = [(1, [g._xl_cell(f"{chr(65 + c)}1", name) for c, name in enumerate(header)], False)]
    for r in range(2, count + 2):
        name = source.f.name()
        comment = comments[r % len(comments)].format(source.f.name(), source.date(), source.clinic(), source.phone())
        row = [name, source.mrn(), source.dob(), source.phone(), ["active", "inactive", "pending"][r % 3],
               f"{60 + r % 50} kg", comment]
        cells.append((r, [g._xl_cell(f"{chr(65 + c)}{r}", value) for c, value in enumerate(row)], False))
    return "clinic_list.xlsx", g.build_xlsx([("Visits", g._xl_sheet(cells), False)])


def pdf(count: int = 100) -> tuple[str, bytes]:
    from tests.fixtures.synthetic.generate import PdfBuilder, text_stream

    lines = [line[:95] for line in _lines(count * 2500)]
    book, size = PdfBuilder(), 36
    for page in range(count):
        book.page(text_stream([f"Page {page + 1}", ""] + [lines[(page * size + i) % len(lines)] for i in range(size)]))
    return "chart.pdf", book.build()


def scan(count: int = 5) -> tuple[str, bytes]:
    from tests.fixtures.synthetic.generate import SCAN_STREAM, PdfBuilder, text_picture

    lines = [line[:80] for line in _lines(count * 2500) if line.strip()]
    book, size = PdfBuilder(), 30
    for page in range(count):
        picture = text_picture([lines[(page * size + i) % len(lines)] for i in range(size)], width=2550, size=48, height=3300)
        book.page(SCAN_STREAM, image=book.picture(picture))
    return "scan.pdf", book.build()


FILES = {"note": note, "word": word, "sheet": sheet, "pdf": pdf, "scan": scan}


# -- the app, without a socket -------------------------------------------------------------------
class App:
    def __init__(self, models: bool, home: Path) -> None:
        from app.engine.main import create_app, default_registry
        from deid.engine import ClinicPrivacyEngine
        from deid.vault.access import DesktopVault
        from deid.vault.keys import MemoryKeyStore

        vault = DesktopVault(home / "vault.db", MemoryKeyStore())
        options = {} if models else {"engines": ("rules",), "verify_engines": ()}
        engine = ClinicPrivacyEngine(vault=vault, **options)
        engine.warm_up()
        self.web = create_app(engine=engine, vault=vault, registry=default_registry(), token="bench", vault_access=vault)
        self.ask("POST", "/v1/vault/setup", {"password": PASSWORD, "pin": PIN, "retention_days": 30})

    def ask(self, method: str, path: str, body: dict | None = None, query: str = "", raw: bytes | None = None,
            kind: str = "application/json"):
        """One call. Returns the answer, read as JSON when it is JSON; raises on a refusal."""
        import asyncio

        data = raw if raw is not None else json.dumps(body).encode() if body is not None else b""
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "scheme": "http",
                 "path": path, "raw_path": path.encode(), "root_path": "", "query_string": query.encode(),
                 "headers": [(b"host", b"127.0.0.1"), (b"authorization", b"Bearer bench"),
                             (b"content-type", kind.encode()), (b"content-length", str(len(data)).encode())],
                 "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
        parts, answer = [{"type": "http.request", "body": data, "more_body": False}], {"status": 0, "type": b"", "body": []}

        async def receive():
            if parts:
                return parts.pop()
            await asyncio.Event().wait()

        async def send(message):
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
                answer["type"] = dict(message["headers"]).get(b"content-type", b"")
            else:
                answer["body"].append(message.get("body", b""))

        asyncio.run(self.web(scope, receive, send))
        out = b"".join(answer["body"])
        if answer["status"] >= 400:
            raise RuntimeError(f"{method} {path}: {answer['status']} {out[:300]!r}")
        return json.loads(out) if answer["type"].startswith(b"application/json") and out else out

    def send_file(self, path: str, name: str, data: bytes, **fields: str):
        mark = "bench-boundary"
        text = "".join(f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in fields.items())
        head = f'{text}--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'
        return self.ask("POST", path, raw=head.encode() + data + f"\r\n--{mark}--\r\n".encode(),
                        kind=f"multipart/form-data; boundary={mark}")


def memory() -> tuple[float, float]:
    """(now, most so far) in MB, or zeros where the system does not say."""
    try:
        import resource

        most = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == "darwin" else 1024)
        pages = int(Path("/proc/self/statm").read_text().split()[1]) if sys.platform == "linux" else 0
        return pages * os.sysconf("SC_PAGE_SIZE") / 1e6, most
    except (ImportError, OSError, ValueError):
        return 0.0, 0.0


# -- one file, as on the screen ------------------------------------------------------------------
def run_file(app: App, name: str, data: bytes, say=lambda step, seconds: None) -> dict:
    row: dict[str, float] = {}

    def timed(step: str, action, *args, **kw):
        began = time.perf_counter()
        out = action(*args, **kw)
        row[step] = time.perf_counter() - began
        say(step, row[step])
        return out

    job = timed("check", app.send_file, "/v1/jobs", name, data)
    path = f"/v1/jobs/{job['job_id']}"
    view = timed("open", app.ask, "GET", f"{path}/view")
    pages = [p["number"] for p in view["pages"]][:6]
    if pages:
        for version in ("original", "shared"):
            timed("page" if version == "original" else "page shared", lambda v=version: [
                app.ask("GET", f"{path}/pages/{n}", query=f"version={v}") for n in pages])
        row["page"], row["page shared"] = row["page"] / len(pages), row["page shared"] / len(pages)
    items = [(u, h) for u in view["units"] for h in u["highlights_original"]]
    names = [h for _, h in items if h["category"] in ("PATIENT", "PERSON", "DOCTOR") and h["status"] in ("auto", "review")]
    if names:
        item = max(names, key=lambda h: h["group_size"] or 1)
        timed("decide", app.ask, "POST", f"{path}/findings/{item['finding_id']}", {"action": "remove", "scope": "same"})
        timed("undo", app.ask, "POST", f"{path}/findings/{item['finding_id']}", {"action": "reopen", "scope": "same"})
    unit, start = next(((u, u["original"].find("weekly")) for u in view["units"]
                        if "weekly" in u["original"] and not u["hidden"]), (None, 0))
    if unit is not None:
        timed("mark all", app.ask, "POST", f"{path}/findings",
              {"unit_id": unit["unit_id"], "start": start, "end": start + 6, "category": "PERSON", "everywhere": True})
        marked = next(h for u in app.ask("GET", f"{path}/view")["units"] for h in u["highlights_original"]
                      if h["status"] == "added_by_user")
        timed("unmark all", app.ask, "POST", f"{path}/findings/{marked['finding_id']}", {"action": "undo", "scope": "same"})
    timed("risk", app.ask, "GET", f"{path}/risk")
    began, questions = time.perf_counter(), 0
    while True:                                   # answer every question, one row of the list each, then approve
        held = {(h["group"] or h["finding_id"]): h["finding_id"] for u in app.ask("GET", f"{path}/view")["units"]
                for h in u["highlights_original"] if h["status"] == "review"}
        for finding_id in held.values():
            questions += 1
            app.ask("POST", f"{path}/findings/{finding_id}", {"action": "remove", "scope": "same"})
        if held:
            continue
        row["each question"] = (time.perf_counter() - began) / max(questions, 1)
        try:
            timed("approve", app.ask, "POST", f"{path}/approve", {"attestation": True})
            break
        except RuntimeError as refused:           # words that read as identifying once laid out (D-51): asked now
            if "download_check" not in str(refused):
                raise
    row["questions"] = questions
    own = "pdf" if name.endswith(".pdf") else name.rsplit(".", 1)[1]
    shared = timed("download", app.ask, "POST", f"{path}/export", {"format": own})
    timed("restore", app.send_file, "/v1/restore/file", f"answer.{own}", shared, pin=PIN)
    row["peak MB"] = memory()[1]
    app.ask("DELETE", path)
    del view, items, names, shared, unit
    gc.collect()
    row["closed MB"] = memory()[0]
    return row


# -- opening the app -----------------------------------------------------------------------------
def opening() -> dict:
    """From starting the program the window starts until the PIN screen can show, and until the
    models are ready (a second time too: the files are then in the computer's own cache)."""
    with tempfile.TemporaryDirectory() as home:
        env = {**os.environ, "CLINICSAFEAI_HOME": home, "DEID_DEV_ALLOW_UNENCRYPTED_DISK": "1",
               "DEID_DEV_MEMORY_KEYSTORE": "1", "DEID_DEV_UNVERIFIED_MODELS": "0"}
        began = time.perf_counter()
        child = subprocess.Popen([sys.executable, "-m", "app.launcher", "--engine-child"], cwd=ROOT, env=env,
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        row, hello = {}, None
        for line in child.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if "clinicsafeai_error" in message:
                raise RuntimeError(message["clinicsafeai_error"])
            if "clinicsafeai_engine" in message:
                row["PIN screen"], hello = time.perf_counter() - began, message["clinicsafeai_engine"]
                break
        while hello is not None:
            if _health(hello)["models_verified"]:
                row["ready"] = time.perf_counter() - began
                break
            time.sleep(0.05)
        child.stdin.close()
        child.wait(30)
        return row


def _health(hello: dict) -> dict:
    """The engine's own health answer over the loopback port, with a plain socket."""
    import socket

    with socket.create_connection((hello["host"], hello["port"]), timeout=60) as line:
        line.sendall(f"GET /v1/health HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: Bearer {hello['token']}\r\n"
                     "Connection: close\r\n\r\n".encode())
        answer = b""
        while part := line.recv(65536):
            answer += part
    return json.loads(answer.split(b"\r\n\r\n", 1)[1])


# -- the table -----------------------------------------------------------------------------------
STEPS = ["check", "open", "page", "page shared", "decide", "undo", "mark all", "unmark all", "risk", "questions",
         "each question", "approve", "download", "restore", "peak MB", "closed MB"]


def table(rows: dict[str, dict]) -> str:
    def shown(step: str, value) -> str:
        if value is None:
            return ""
        if step.endswith("MB") or step == "questions":
            return f"{value:,.0f}"
        return f"{1000 * value:,.0f} ms" if value < 1 else f"{value:,.1f} s"

    used = [s for s in STEPS if any(s in row for row in rows.values())]
    out = ["| | " + " | ".join(rows) + " |", "|---|" + "---:|" * len(rows)]
    return "\n".join(out + [f"| {s} | " + " | ".join(shown(s, row.get(s)) for row in rows.values()) + " |" for s in used])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", action="store_true", help="with the verified models in DEID_MODELS_DIR")
    parser.add_argument("--files", default=",".join(FILES), help=f"some of {', '.join(FILES)}; word:5 is one of 5 pages")
    parser.add_argument("--start", action="store_true", help="measure opening the app instead")
    parser.add_argument("--json", type=Path, help="also write the numbers to this file")
    args = parser.parse_args(argv)
    warnings.filterwarnings("ignore")
    logging.disable(logging.INFO)
    if args.start:
        times = [opening() for _ in range(3)]
        for n, row in enumerate(times, 1):
            print(f"start {n}: " + ", ".join(f"{k} {v:.1f} s" for k, v in row.items()), flush=True)
        if args.json:
            args.json.write_text(json.dumps(times, indent=1), encoding="utf-8")
        return 0
    if not args.models:
        os.environ.setdefault("DEID_DEV_UNVERIFIED_MODELS", "1")
    sys.stderr = io.StringIO()                    # audit events of the calls
    rows = {}
    with tempfile.TemporaryDirectory() as home:
        app = App(args.models, Path(home))
        print(f"memory before the first file: {memory()[0]:,.0f} MB", flush=True)
        for key in args.files.split(","):
            kind, _, count = key.partition(":")
            name, data = FILES[kind](int(count)) if count else FILES[kind]()
            rows[key] = run_file(app, name, data, lambda step, seconds, key=key: print(f"{key} {step}: {seconds:.3f} s", flush=True))
    print("\n" + table(rows))
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
