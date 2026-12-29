"""The disk of the server fills up while people work (R1.3, SEC-4, D-65): nothing that was saved is lost, everyone is told
what is wrong, and work goes on by itself once there is room.    python tests/production/disk_full.py   (as root: it mounts a small disk)
"""

import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from crash import look_inside
from lab import Problem, Refused, Server, note, open_clinic

MEGABYTES = 48


def tried(work) -> str:
    try:
        work()
        return "ok"
    except Refused as no:
        return str(no)
    except Problem as no:
        return no.code


def main() -> int:
    draw, out = random.Random(5), {}
    with tempfile.TemporaryDirectory() as folder:
        disk = Path(folder) / "disk"
        disk.mkdir()
        subprocess.run(["mount", "-t", "tmpfs", "-o", f"size={MEGABYTES}m", "tmpfs", str(disk)], check=True)
        try:
            server = Server(disk / "server", Path(folder) / "keys.json")
            server.start()
            boss, (omar, ann), _ = open_clinic(server, f"localhost:{server.port}", 2)
            saved = [(omar.share("note.txt", *_pair(draw))) for _ in range(5)]
            filler = disk / "filler"

            def fill() -> None:
                with open(filler, "ab", buffering=0) as f:
                    for size in (1 << 20, 1 << 14, 1 << 10, 1):
                        try:
                            while f.write(b"x" * size) == size:
                                pass
                        except OSError:
                            pass

            fill()
            text, _ = note(draw)
            out["full"] = {
                "check and share": [tried(lambda: omar.share("note.txt", text, "txt")) for _ in range(5)],
                "see shared files": tried(lambda: ann.json("POST", "/shared/search", {"query": ""})),
                "restore": tried(lambda: ann.json("POST", "/restore", {"text": saved[0][1].decode()})),
                "sign in": tried(ann.sign_in), "add a person": tried(lambda: boss.json("POST", "/accounts", {"login": "late.one", "name": "Late One", "roles": ["check"]})),
                "health": tried(lambda: boss.json("GET", "/health")), "alive": server.proc.poll() is None}
            fill()
            server.stop()
            try:
                server.start(60)
                out["started on a full disk"] = "yes"
            except RuntimeError as exc:
                out["started on a full disk"] = str(exc).strip().splitlines()[-1]
            filler.unlink()
            if server.proc.poll() is not None:
                server.start()
            for who in (boss, omar, ann):
                who.sign_in()
            out["room again"] = {"check and share": tried(lambda: saved.append(omar.share("note.txt", *_pair(draw)))),
                                 "sign in": tried(ann.sign_in)}
            listed = {f["name"] for f in ann.json("POST", "/shared/search", {"query": ""})["items"]}
            assert {name for name, _ in saved} <= listed, "a saved file is gone"
            for _, coded in saved:
                assert ann.json("POST", "/restore", {"text": coded.decode()})["restored"] >= 3
            server.stop()
            out["inside"] = look_inside(server)
        finally:
            subprocess.run(["umount", "-l", str(disk)], check=False)
    print(json.dumps(out, indent=1))
    return 0


def _pair(draw) -> tuple[bytes, str]:
    return note(draw)[0], "txt"


if __name__ == "__main__":
    sys.exit(main())
