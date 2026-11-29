"""Entry point for `python -m app.launcher` and for the built app (PyInstaller script)."""

import multiprocessing
import os
import sys


def start() -> None:
    multiprocessing.freeze_support()          # the built app must not start itself again in a child
    from app.launcher import core
    code = core.main()
    # By now the window has closed and the engine has stopped (the vault is locked). The window
    # library can leave a thread waiting on a web view that is gone, which would keep the program
    # running with no window (D-40), so it ends here instead of waiting for every thread.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:                     # noqa: BLE001 - a windowed app may have no streams
            pass
    os._exit(code if isinstance(code, int) else 1)


if __name__ == "__main__":
    start()
