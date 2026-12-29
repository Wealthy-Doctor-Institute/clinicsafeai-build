"""A clinic at work for a while, with the real models (R6.4, SEC-3, SEC-4, D-65): people check, share, find and restore
files at the same time. Every download is looked through for the details of its patient, every file taken from a
colleague is compared with what the colleague put in, and time and memory are written down.
    DEID_MODELS_DIR=models python tests/production/load.py --people 8 --minutes 15 --models
"""

import argparse
import json
import random
import re
import sys
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path

from lab import CODE, Problem, Refused, Server, note, open_clinic, summary

from tests.fixtures.synthetic import generate

FILES = {"docx": generate.docx_note, "xlsx": generate.xlsx_table, "pdf": generate.pdf_note, "csv": generate.csv_table}


class Clinic:
    """What everybody did, so that others can check it."""

    def __init__(self) -> None:
        self.lock, self.shared, self.problems, self.done = threading.Lock(), {}, [], Counter()

    def wrong(self, what: str) -> None:
        with self.lock:
            self.problems.append(what)


def one_person(who, clinic: Clinic, until: float, draw: random.Random, pause: float) -> None:
    while time.monotonic() < until:
        try:
            if draw.random() < 0.6 or not clinic.shared:
                if draw.random() < 0.75:
                    data, details = note(draw)
                    name, fmt = "note.txt", "txt"
                else:
                    fmt = draw.choice(list(FILES))
                    fixture = FILES[fmt]()
                    data, details, name = fixture.data, tuple(v for v in fixture.values() if len(v) > 6), f"file.{fmt}"
                saved, coded = who.share(name, data, fmt)
                if fmt in ("txt", "csv") and any(d.encode() in coded for d in details):
                    clinic.wrong(f"a detail in {saved}")
                with clinic.lock:
                    if saved in clinic.shared:
                        clinic.problems.append(f"two files called {saved}")
                    clinic.shared[saved] = (data, details, fmt, coded)
                clinic.done["checked and shared"] += 1
            else:
                saved = draw.choice(list(clinic.shared))
                data, details, fmt, coded = clinic.shared[saved]
                found = who.json("POST", "/shared/search", {"query": saved}, name="find a file")["items"]
                if [f["name"] for f in found] != [saved]:
                    clinic.wrong(f"{saved} is not found by its name")
                    continue
                status, _, original = who.call("POST", f"/shared/{found[0]['file_id']}/original", name="the original")
                if status != 200 or original != data:
                    clinic.wrong(f"the original of {saved} is another ({status})")
                status, headers, back = who.call("POST", f"/shared/{found[0]['file_id']}/names", name="with the names")
                if status != 200 or int(headers.get("x-unknown-count", 1)):
                    clinic.wrong(f"{saved} came back with codes left ({status})")
                if fmt == "txt" and details[0].encode() not in back:
                    clinic.wrong(f"{saved} came back without its patient")
                codes = sorted({c.decode() for c in CODE.findall(coded)})
                if codes:
                    answer = who.json("POST", "/restore", {"text": "Summary: " + ", ".join(codes)}, name="restore an answer")
                    if answer["unknown_tokens"]:
                        clinic.wrong(f"codes of {saved} do not restore")
                clinic.done["found and restored"] += 1
        except (Refused, Problem) as no:
            clinic.wrong(f"{type(no).__name__} {no}")
            time.sleep(1)
        time.sleep(draw.expovariate(1 / pause) if pause else 0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, default=8)
    parser.add_argument("--minutes", type=float, default=15)
    parser.add_argument("--pause", type=float, default=5.0, help="seconds between two things a person does, on average")
    parser.add_argument("--models", action="store_true")
    args = parser.parse_args()
    clinic, memory = Clinic(), []
    with tempfile.TemporaryDirectory() as folder:
        server = Server(Path(folder) / "server", Path(folder) / "keys.json", models=args.models)
        server.start(300)
        boss, people, _ = open_clinic(server, f"localhost:{server.port}", args.people)
        began = time.monotonic()
        while boss.json("GET", "/health")["models_loading"]:
            time.sleep(1)
        ready = time.monotonic() - began
        people[0].share("warm.txt", note(random.Random(0))[0], "txt")
        until = time.monotonic() + args.minutes * 60
        for who in people:
            who.times.clear()
        workers = [threading.Thread(target=one_person, args=(who, clinic, until, random.Random(f"p{n}"), args.pause)) for n, who in enumerate(people)]
        for w in workers:
            w.start()
        while any(w.is_alive() for w in workers):
            memory.append(server.memory())
            time.sleep(10)
        boss.sign_in()                                       # nobody used the manager's screen for a quarter of an hour
        listed = boss.json("GET", "/clinic")
        total = people[0].json("POST", "/shared/search", {"query": ""})["total"]
        size = (server.home / "vault.db").stat().st_size
        log = (server.home / "audit" / "audit.jsonl").read_text()
        details = {d for _, ds, _, _ in clinic.shared.values() for d in ds}
        server.stop()
        # Random ids of 32 letters and digits hold any seven digits now and then: they are taken out before the look.
        log = re.sub(r"\b[0-9a-f]{32}\b", "", log)
        on_disk = log.encode() + b"".join(p.read_bytes() for p in server.home.rglob("*") if p.is_file() and p.name != "audit.jsonl")
        in_log = [log[max(0, m.start() - 40):m.end() + 40] for d in details for m in re.finditer(re.escape(d), log)]
        step = max(1, len(memory) // 12)
        out = {"people": args.people, "minutes": args.minutes, "models": args.models, "ready after": f"{ready:.0f} s", "done": dict(clinic.done),
               "shared files": [total - 1, len(clinic.shared)], "times": summary(people), "memory over the time (MB)":
               [sum(part) // len(part) for i in range(0, len(memory), step) if (part := memory[i:i + step])], "highest": max(memory), "vault": f"{size / 1e6:.1f} MB",
               "signed in": listed["signed_in"], "a detail in the log": in_log,
               "a detail on the disk": sum(d.encode() in on_disk for d in details), "wrong": Counter(clinic.problems).most_common(12)}
    print(json.dumps(out, indent=1))
    return 0 if not clinic.problems and not out["a detail in the log"] and not out["a detail on the disk"] else 1


if __name__ == "__main__":
    sys.exit(main())
