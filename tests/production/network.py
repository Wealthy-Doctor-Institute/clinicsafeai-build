"""Two and three "computers" on one network (R1.3, SEC-1, SEC-9, D-65), each a Linux network namespace with an address of
its own, joined by a bridge. As root:    python tests/production/network.py

The server runs on one; the apps of Omar and Ann on others. Also: a slow network, one that is cut in the middle of a
file, a server that gets another address, one that goes off and comes back, and a stranger's server in its place.
"""

import json
import os
import random
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from lab import CODE, Problem, Refused, Server, joined, note, open_clinic

NET, CLINIC, OTHER = "10.77.0", "csa-clinic", "csa-other"


def sh(*command: str, check: bool = True) -> str:
    return subprocess.run(command, check=check, capture_output=True, text=True).stdout


def computers() -> None:
    """This process is on the bridge (.1); the server's computer is .2, another one .3."""
    tidy()
    sh("ip", "link", "add", "csa-br", "type", "bridge")
    sh("ip", "addr", "add", f"{NET}.1/24", "dev", "csa-br")
    sh("ip", "link", "set", "csa-br", "up")
    for n, name in ((2, CLINIC), (3, OTHER)):
        sh("ip", "netns", "add", name)
        sh("ip", "link", "add", f"csa-{n}", "type", "veth", "peer", "name", "eth0", "netns", name)
        sh("ip", "link", "set", f"csa-{n}", "master", "csa-br", "up")
        sh("ip", "netns", "exec", name, "ip", "addr", "add", f"{NET}.{n}/24", "dev", "eth0")
        sh("ip", "netns", "exec", name, "ip", "link", "set", "eth0", "up")
        sh("ip", "netns", "exec", name, "ip", "link", "set", "lo", "up")


def tidy() -> None:
    for name in (CLINIC, OTHER):
        sh("ip", "netns", "del", name, check=False)
    sh("ip", "link", "del", "csa-br", check=False)


class Wire(threading.Thread):
    """A wire between an app and the server that can be slow, or cut after so many bytes in one direction."""

    def __init__(self, target: tuple[str, int], delay: float = 0.0, rate: int = 0, cut_up: int = 0, cut_down: int = 0) -> None:
        super().__init__(daemon=True)
        self.target, self.delay, self.rate, self.cut = target, delay, rate, {"up": cut_up, "down": cut_down}
        self.listening = socket.create_server((f"{NET}.1", 0))
        self.address = f"{NET}.1:{self.listening.getsockname()[1]}"
        self.start()

    def run(self) -> None:
        while True:
            try:
                near, _ = self.listening.accept()
            except OSError:
                return
            far = socket.create_connection(self.target)
            for way, a, b in (("up", near, far), ("down", far, near)):
                threading.Thread(target=self._carry, args=(way, a, b), daemon=True).start()

    def _carry(self, way: str, a: socket.socket, b: socket.socket) -> None:
        passed = 0
        try:
            while data := a.recv(16_384):
                time.sleep(self.delay + (len(data) / self.rate if self.rate else 0))
                passed += len(data)
                if self.cut[way] and passed > self.cut[way]:
                    break
                b.sendall(data)
        except OSError:
            pass
        for s in (a, b):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def outcome(work) -> str:
    try:
        work()
        return "ok"
    except Refused as no:
        return str(no)
    except Problem as no:
        return no.code


def main() -> int:
    draw, out = random.Random(11), {}
    computers()
    try:
        with tempfile.TemporaryDirectory() as folder:
            server = Server(Path(folder) / "server", Path(folder) / "keys.json", port=8443, before=("ip", "netns", "exec", CLINIC))
            server.start()
            here = f"{NET}.2"
            while outcome(lambda: joined(here, server.about["check_code"], "x")) != "ok":
                time.sleep(0.2)
            boss, (omar, ann), _ = open_clinic(server, here, 2)
            code = server.about["check_code"]

            # -- one shares, the other has it with the names, and as it was
            text, details = note(draw)
            name, coded = omar.share("note.txt", text, "txt")
            found = ann.json("POST", "/shared/search", {"query": details[0].split()[1]})["items"][0]
            back = ann.call("POST", f"/shared/{found['file_id']}/names")[2]
            original = ann.call("POST", f"/shared/{found['file_id']}/original")[2]
            out["shared from one computer to another"] = details[0].encode() in back and original == text and details[0].encode() not in coded

            # -- what the server's computer opens to the network
            open_ports = [p for p in range(1, 65536) if _open(here, p)]
            out["ports open on the server's computer"] = open_ports

            # -- the same with 150 ms and 250 KB a second between them
            wire = Wire((here, 8443), delay=0.15, rate=250_000)
            slow = joined(wire.address, code, "person00")
            slow.secret, slow.step, slow.check = omar.secret, omar.step, "none"
            slow.sign_in()
            big = "\n".join(note(draw)[0].decode() for _ in range(40)).encode()
            began = time.perf_counter()
            slow.share("big.txt", big, "txt")
            out["a file of 40 notes over a slow network"] = f"{time.perf_counter() - began:.0f} s"

            # -- cut in the middle of a file going up, and coming down
            before = len(ann.json("POST", "/shared/search", {"query": ""})["items"])
            cut = joined(here, code, "person00")
            cut.secret, cut.step = slow.secret, slow.step
            cut.sign_in()
            straight, cut.link._link.addresses = cut.link._link.addresses, _to(Wire((here, 8443), cut_up=60_000).address)
            picture = os.urandom(400_000)
            out["cut while a file goes up"] = outcome(lambda: cut.add_file("scan.png", picture))
            cut.link._link.addresses = straight
            cut_name, cut_coded = cut.share("note.txt", note(draw)[0] + b"\n" + b"Stable. " * 40_000, "txt")
            file_id = next(f["file_id"] for f in cut.json("POST", "/shared/search", {"query": ""})["items"] if f["name"] == cut_name)
            cut.link._link.addresses = _to(Wire((here, 8443), cut_down=120_000).address)
            out["cut while a file comes down"] = outcome(lambda: cut.call("GET", f"/shared/{file_id}"))
            cut.link._link.addresses = straight
            out["whole when asked again"] = cut.call("GET", f"/shared/{file_id}")[2] == cut_coded
            out["nothing half shared"] = len(ann.json("POST", "/shared/search", {"query": ""})["items"]) == before + 1

            # -- the server gets another address: an app that knows its other ones goes on with its sign-in
            ann.link._remember_addresses({"addresses": ["clinic-pc.invalid", f"{NET}.22"], "port": 8443}, ann.link._link)
            sh("ip", "netns", "exec", CLINIC, "ip", "addr", "add", f"{NET}.22/24", "dev", "eth0")
            sh("ip", "netns", "exec", CLINIC, "ip", "addr", "del", f"{NET}.2/24", "dev", "eth0")
            sh("ip", "netns", "exec", CLINIC, "ip", "addr", "replace", f"{NET}.22/24", "dev", "eth0")
            sh("ip", "neigh", "flush", "all")
            began = time.perf_counter()
            out["after the server's address changed"] = [outcome(lambda: ann.json("GET", "/session")), ann.link.json()["address"],
                                                         f"{time.perf_counter() - began:.0f} s"]
            sh("ip", "netns", "exec", CLINIC, "ip", "addr", "add", f"{NET}.2/24", "dev", "eth0")

            # -- off, and on again: the app only has to sign in
            server.kill()
            out["while the server is off"] = outcome(lambda: ann.json("GET", "/session"))
            server.start()
            until = time.monotonic() + 60
            while (now := outcome(lambda: ann.json("GET", "/session"))) != "ok" and time.monotonic() < until:
                time.sleep(0.5)
            out["when it is back"] = [now, ann.json("GET", "/session")["state"]]
            ann.sign_in()
            out["and after signing in"] = outcome(lambda: ann.json("POST", "/restore", {"text": coded.decode()}))

            # -- a stranger's ClinicSafeAI server takes its place on the network
            server.stop()
            stranger = Server(Path(folder) / "stranger", Path(folder) / "stranger.json", port=8443, before=("ip", "netns", "exec", CLINIC))
            stranger.start()
            time.sleep(2)
            out["another server in its place"] = [outcome(lambda: ann.json("GET", "/session")), outcome(lambda: joined(here, code, "x"))]
            stranger.stop()
            out["codes in the shared file"] = len(set(CODE.findall(coded)))
    finally:
        tidy()
    print(json.dumps(out, indent=1))
    return 0


def _open(host: str, port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def _to(address: str):
    from app.engine.clinic.network import parse_address

    return (parse_address(address),)


if __name__ == "__main__":
    sys.exit(main())
