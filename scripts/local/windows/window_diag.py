"""Diagnose the app window self-test on this computer.

Runs `--self-test-window --rules-only` from the source in this folder, with an invented note,
temporary records (_local_build/diag-home) and an in-memory key store, so this computer's own
ClinicSafeAI records and key store entry are never touched. Every script the window runs is
logged with how long it took, and if anything hangs for 5 minutes the stack of every thread is
written to the log before it stops. Log: _local_build/logs/window-diag.log
"""
import faulthandler
import os
import shutil
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
HERE = REPO / "_local_build"            # logs and temporary records; git ignores this folder
sys.path.insert(0, str(REPO))
os.chdir(REPO)
(HERE / "logs").mkdir(parents=True, exist_ok=True)
log = open(HERE / "logs" / "window-diag.log", "w", encoding="utf-8", buffering=1)
os.dup2(log.fileno(), 2)
sys.stderr = log
home = HERE / "diag-home"
shutil.rmtree(home, ignore_errors=True)
home.mkdir()
os.environ.update({"CI": "true", "DEID_DEV_MEMORY_KEYSTORE": "1", "DEID_DEV_ALLOW_UNENCRYPTED_DISK": "1",
                   "DEID_DEV_UNVERIFIED_MODELS": "1", "CLINICSAFEAI_HOME": str(home), "PYWEBVIEW_LOG": "debug"})
faulthandler.dump_traceback_later(300, exit=True, file=log)
START = time.monotonic()


def say(message: str) -> None:
    print(f"[{time.monotonic() - START:6.1f}s] {message}", file=log, flush=True)


from app.launcher import core, native  # noqa: E402

real_run = native._run


def traced_run(window, script):
    say(f"run_js start: {script[:90]!r}")
    value = real_run(window, script)
    say(f"run_js done -> {str(value)[:90]!r}")
    return value


native._run = traced_run
real_save = native.Bridge.save_file


def traced_save(self, name, data, ticket=None):
    say(f"bridge.save_file called, ticket {ticket!r}")
    answer = real_save(self, name, data, ticket)
    say(f"bridge.save_file answered {answer}")
    return answer


native.Bridge.save_file = traced_save
say(f"python {sys.version.split()[0]}, starting the window self-test")
code = core.main(["--self-test-window", "--rules-only", "--report", str(HERE / "logs" / "window-diag-report.txt")])
say(f"exit code {code}")
log.flush()
os._exit(code)
