"""The power goes while people work (R1.3, R7.5, SEC-4, D-65): the server is killed at a random moment, again and again.

After every start: the vault is whole, everything somebody was given as saved is there, its codes restore, and nothing is
half shared.    python tests/production/crash.py --rounds 25
"""

import argparse
import json
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

from lab import CODE, FileKeyStore, Problem, Refused, Server, add_person, note, open_clinic

from deid.vault.clinic import open_clinic_vault


def work(who, draw, saved: list, stop: threading.Event, seen: dict) -> None:
    while not stop.is_set():
        text, details = note(draw)
        try:
            name, coded = who.share("note.txt", text, "txt")
            saved.append((name, coded, text, details))
        except Refused as no:
            seen[str(no)] = seen.get(str(no), 0) + 1
            if no.code == "signed_out":
                return
        except Problem as gone:                             # the server is gone
            seen[gone.code] = seen.get(gone.code, 0) + 1
            return


def look_inside(server: Server) -> dict:
    """The vault file while the server is down, opened with its key."""
    with open_clinic_vault(server.home / "vault.db", FileKeyStore(server.keys)) as vault, vault.batch() as db:
        whole = db.execute("PRAGMA integrity_check").fetchall()
        encrypted = db.execute("PRAGMA cipher_integrity_check").fetchall()
        orphans = db.execute("SELECT count(*) FROM documents WHERE doc_id NOT IN (SELECT doc_id FROM shared_files)").fetchone()[0]
        bare = db.execute("SELECT count(*) FROM shared_files WHERE doc_id NOT IN (SELECT doc_id FROM documents)").fetchone()[0]
        broken = db.execute("PRAGMA foreign_key_check").fetchall()
    assert whole == [("ok",)] and encrypted == [] and broken == [], (whole, encrypted, broken)
    return {"originals without a file": orphans, "files without an original": bare}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=25)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    draw, seen, saved = random.Random(args.seed), {}, []
    with tempfile.TemporaryDirectory() as folder:
        server = Server(Path(folder) / "server", Path(folder) / "keys.json")
        server.start()
        boss, people, _ = open_clinic(server, f"localhost:{server.port}", 0)
        # A sign-in takes a new code of the authenticator, one each half minute: three shifts of people take turns.
        shifts = [[add_person(boss, f"localhost:{server.port}", server.about["check_code"], f"shift{s}.{n}") for n in range(3)] for s in range(4)]
        readers = [add_person(boss, f"localhost:{server.port}", server.about["check_code"], f"reader{n}") for n in range(4)]
        checked = 0
        for turn in range(args.rounds):
            shift, stop = shifts[turn % len(shifts)], threading.Event()
            if turn:                                         # the restart ended every sign-in
                for who in shift:
                    who.sign_in()
            while shift[0].json("GET", "/health").get("models_loading"):
                time.sleep(0.2)
            workers = [threading.Thread(target=work, args=(who, random.Random(f"{args.seed}/{turn}/{n}"), saved, stop, seen)) for n, who in enumerate(shift)]
            for w in workers:
                w.start()
            time.sleep(draw.uniform(0.2, 3.0))
            server.kill()
            stop.set()
            for w in workers:
                w.join()
            inside = look_inside(server)
            assert inside["files without an original"] == 0, inside
            server.start()
            reader = readers[turn % len(readers)]
            reader.sign_in()
            listed = {f["name"] for f in reader.json("POST", "/shared/search", {"query": ""})["items"]}
            for name, coded, text, details in saved[checked:]:
                assert name in listed, f"{name} was given as saved and is not there"
                back = reader.json("POST", "/restore", {"text": coded.decode()})
                assert details[0] in back["text"] and details[1] in back["text"], "a code does not restore"
                assert not any(d.encode() in coded for d in details), "a detail is in a download"
            checked = len(saved)
            print(f"round {turn + 1}: {len(saved)} files so far, all there", flush=True)
        server.stop()
        look_inside(server)
        names = [s[0] for s in saved]
        assert len(names) == len(set(names)), "two downloads have one name"
        print(json.dumps({"rounds": args.rounds, "files": len(saved), "codes": sum(len(set(CODE.findall(s[1]))) for s in saved), "answers": seen}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
