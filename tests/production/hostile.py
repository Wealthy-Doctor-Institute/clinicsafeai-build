"""Somebody on the clinic's network who means harm, or a program gone wrong (SEC-8, SEC-9, SEC-10, D-65).

Every route is called by nobody, and by people with every set of roles, with bodies made at random; connections are
opened and left lying; bodies are larger than allowed; names and paths are made up. Expected: a refusal in plain words each time, no
error of the server, no patient's name to anybody who may not see it, and the server still there for the others.
    python tests/production/hostile.py --calls 6000
"""

import argparse
import itertools
import json
import random
import socket
import ssl
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

from lab import PASSWORD, Server, add_person, note, open_clinic

from app.engine.clinic import app as clinic_app
from contracts import ROLES

SKIP = {("DELETE", "/v1/session"), ("PUT", "/v1/session/password")}       # they end or change the caller's own sign-in
STRANGE = [None, True, -1, 0, 1e308, "", " ", "\x00", "a" * 5000, "../../etc/passwd", "' OR 1=1 --", "[PATIENT-000000]", "[PATIENT-7K3Q9F]",
           "\ud83d\ude00", "\u202e", [], [None], {}, {"a": {"b": []}}, "remove", "same", "keep", 2**63, "f" + "0" * 12, "u" + "0" * 12]
FIELDS = ("query text login password code start_code name roles active token days retention_days recovery_passphrase setup_code clinic action scope "
          "format unit_id start end category attestation remember pin enrolment current new always never codes page bbox wording").split()


def body(draw: random.Random):
    kind = draw.random()
    if kind < 0.08:
        return draw.choice([b"", b"{", b"[]", b"null", b'{"a":', b"\xff\xfe", b"[" * 4000, b'{"query":' + b"[" * 3000 + b"]" * 3000 + b"}"])
    return {name: draw.choice(STRANGE) if draw.random() < 0.8 else draw.choice(FIELDS) for name in draw.sample(FIELDS, draw.randrange(0, 7))}


def fuzz(callers: dict, ids: list[str], calls: int, forbidden: tuple[str, ...]) -> dict:
    draw, answers, wrong = random.Random(3), Counter(), []
    routes = [(m, r.path) for r in clinic_app._routes() for m in r.methods if (m, r.path) not in SKIP and m != "HEAD"]
    for n in range(calls):
        (method, path), (roles, who) = routes[n % len(routes)], draw.choice(list(callers.items()))
        while "{" in path:
            path = path[:path.index("{")] + draw.choice([*ids, "x", "%2e%2e", "0", "T-00000000"]) + path[path.index("}") + 1:]
        kind = draw.choice(["application/json"] * 6 + ["text/plain", "multipart/form-data; boundary=x", "multipart/form-data"])
        if method != "GET" and who.check != "none" and draw.random() < 0.1:
            keep, who.check = who.check, "wrong"
            status, _, data = who.call(method, path.removeprefix("/v1"), body(draw), kind)
            who.check = keep
            if status < 400:
                wrong.append(("a change without the check value", method, path))
        else:
            status, _, data = who.call(method, path.removeprefix("/v1"), body(draw) if method != "GET" else None, kind)
        answers[f"{status // 100}xx"] += 1
        if status >= 500 and status != 501:
            wrong.append((status, method, path, data[:120]))
        if "restore" not in roles and any(secret.encode() in data for secret in forbidden):
            wrong.append(("a name to somebody who may not see it", method, path, roles))
    return {"calls": calls, "answers": dict(answers), "wrong": [str(w) for w in wrong[:20]], "how many wrong": len(wrong)}


def raw(port: int, sent: bytes, wait: float = 5.0) -> bytes:
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with socket.create_connection(("127.0.0.1", port), timeout=wait) as plain, context.wrap_socket(plain) as s:
        s.sendall(sent)
        got = b""
        try:
            while part := s.recv(65536):
                got += part
        except (TimeoutError, ssl.SSLError, ConnectionError):
            pass
        return got


def left_lying(port: int, count: int, who) -> dict:
    """Connections that say nothing, or never finish their sentence, while somebody works."""
    context = ssl.create_default_context()
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    lying = []
    for n in range(count):
        try:
            plain = socket.create_connection(("127.0.0.1", port), timeout=5)
            if n % 3 == 0:
                lying.append(plain)                          # not even TLS
                continue
            s = context.wrap_socket(plain)
            if n % 3 == 1:
                s.sendall(b"POST /v1/session HTTP/1.1\r\nHost: localhost\r\nContent-Length: 100000\r\nx-clinicsafeai-check: none\r\n\r\n{")
            lying.append(s)
        except OSError:
            break
    began = time.perf_counter()
    state = who.json("GET", "/session")["state"]
    took = time.perf_counter() - began
    for s in lying:
        s.close()
    return {"connections": len(lying), "somebody else is answered": state, "after": f"{took:.2f} s"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--calls", type=int, default=6000)
    args = parser.parse_args()
    out = {}
    with tempfile.TemporaryDirectory() as folder:
        server = Server(Path(folder) / "server", Path(folder) / "keys.json")
        server.start()
        here = f"localhost:{server.port}"
        boss, (omar,), _ = open_clinic(server, here, 1)
        text, details = note(random.Random(8))
        omar.share("note.txt", text, "txt")
        open_job = omar.add_file("note.txt", text)["job_id"]
        shared = omar.json("POST", "/shared/search", {"query": ""})["items"][0]["file_id"]
        callers = {"nobody": _nobody(here, server)}
        sets = [c for n in range(1, 4) for c in itertools.combinations(ROLES, n)]
        for n, roles in enumerate(sets):
            callers[" ".join(roles)] = add_person(boss, here, server.about["check_code"], f"fuzz{n}", roles)
        # The ids a call can name: not those of the two who are still needed afterwards.
        ids = [open_job, shared, *(p["account_id"] for p in boss.json("GET", "/accounts")["items"] if p["login"].startswith("fuzz"))]
        out["calls made at random"] = fuzz(callers, ids, args.calls, details)
        out["alive"] = server.proc.poll() is None

        port = server.port
        host = b"Host: localhost\r\n"
        asked = {
            "plain http": lambda: _plain(port), "another host's name": lambda: raw(port, b"GET /v1/session HTTP/1.1\r\nHost: evil.example\r\nConnection: close\r\n\r\n"),
            "a path outside the screen": lambda: raw(port, b"GET /../../../../etc/passwd HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n"),
            "the same, written in code": lambda: raw(port, b"GET /%2e%2e/%2e%2e/%2e%2e/etc/passwd HTTP/1.1\r\n" + host + b"Connection: close\r\n\r\n"),
            "a header of a megabyte": lambda: raw(port, b"GET / HTTP/1.1\r\n" + host + b"X: " + b"a" * 1_000_000 + b"\r\n\r\n"),
            "two lengths": lambda: raw(port, b"POST /v1/session HTTP/1.1\r\n" + host + b"Content-Length: 5\r\nContent-Length: 50\r\n\r\nhello"),
            "nonsense": lambda: raw(port, b"\x00\x01\x02 nonsense\r\n\r\n")}
        out["sent by hand"] = {what: _first_line(ask) for what, ask in asked.items()}
        big = b"x" * (60 * 1024 * 1024)
        out["a file over the limit"] = omar.call("POST", "/jobs", big, "multipart/form-data; boundary=x")[0]
        out["a sign-in of 60 MB"] = callers["nobody"].call("POST", "/session", big)[0]
        out["left lying"] = left_lying(port, 400, boss)
        out["and then"] = boss.json("GET", "/session")["state"]

        # guessing a password: how many tries an hour does one login allow
        tries = Counter(callers["nobody"].call("POST", "/session", {"login": "sarah.lee", "password": PASSWORD, "code": f"{n:06d}"})[0] for n in range(12))
        out["guessing the six digits"] = {str(k): v for k, v in tries.items()}
        out["memory"] = f"{server.memory()} MB"
        log = (server.home / "audit" / "audit.jsonl").read_text()
        out["a detail in the log"] = any(d in log for d in (*details, PASSWORD, "fuzz0"))
        server.stop()
        on_disk = b"".join(p.read_bytes() for p in server.home.rglob("*") if p.is_file())
        out["a detail on the disk"] = any(d.encode() in on_disk for d in (*details, PASSWORD, "Hill Street"))
    print(json.dumps(out, indent=1))
    good = out["alive"] and not out["calls made at random"]["how many wrong"] and not out["a detail in the log"] and not out["a detail on the disk"]
    return 0 if good else 1


def _nobody(here: str, server: Server):
    from lab import joined

    return joined(here, server.about["check_code"], "nobody")


def _plain(port: int) -> bytes:
    with socket.create_connection(("127.0.0.1", port), timeout=5) as s:
        s.sendall(b"GET /v1/session HTTP/1.1\r\nHost: localhost\r\n\r\n")
        return s.recv(1000)


def _first_line(ask) -> str:
    try:
        return ask().split(b"\r\n")[0].decode("latin-1")[:80] or "closed without an answer"
    except OSError as exc:
        return f"refused ({type(exc).__name__})"


if __name__ == "__main__":
    sys.exit(main())
