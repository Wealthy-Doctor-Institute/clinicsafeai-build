"""Entry point for `python -m app.launcher` and for the built app (PyInstaller script)."""

import multiprocessing
import sys


def start() -> None:
    multiprocessing.freeze_support()          # the built app must not start itself again in a child
    from app.launcher.core import main
    sys.exit(main())


if __name__ == "__main__":
    start()
