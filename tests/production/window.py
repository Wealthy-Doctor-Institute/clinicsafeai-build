"""The app's real window at work on a clinic's server (R1.3, D-35, D-76): a new person joins with an invitation and presses every
button that gives a file. Build machines do the same with the installed app (.github/scripts/clinic_server_check.py).

    python tests/production/window.py      (needs pywebview, and on Linux its Qt and a display, such as xvfb-run)
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from lab import ROOT, Server, invite, open_clinic


def main() -> int:
    with tempfile.TemporaryDirectory() as folder:
        server = Server(Path(folder) / "server", Path(folder) / "keys.json").start()
        try:
            address = f"localhost:{server.port}"
            boss, _, _ = open_clinic(server, address, 0)
            given = Path(folder) / "invitation.txt"
            given.write_text(invite(boss, address, server.about["check_code"], "omar.diaz"), encoding="utf-8")
            switches = {name: "1" for name in ("DEID_DEV_UNVERIFIED_MODELS", "DEID_DEV_ALLOW_UNENCRYPTED_DISK", "DEID_DEV_MEMORY_KEYSTORE")}
            command = [sys.executable, "-m", "app.launcher", "--self-test-window", "--rules-only", "--invitation", str(given)]
            return subprocess.run(command, cwd=ROOT, check=False,
                                  env={**os.environ, **switches, "CI": "true", "CLINICSAFEAI_HOME": str(Path(folder) / "home")}).returncode
        finally:
            server.stop()


if __name__ == "__main__":
    sys.exit(main())
