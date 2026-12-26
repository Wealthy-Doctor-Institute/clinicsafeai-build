"""D-40: the app window runs the engine in a process of its own.

Found on a Windows 11 PC: the window froze at "Starting..." (Not Responding) for 20 minutes. The
window library runs the Windows window on a .NET thread that calls into Python twice a second,
and the engine loaded torch, spaCy and the models in the same process. The window process now never
loads the detectors: the engine is a second copy of the app (`--engine-child`) that reports through
a pipe, as the desktop shell was specified (spec 4.2). These tests use a stand-in child that prints
what the engine prints; nothing here is patient data.
"""

import io
import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from app.engine.desktop import StartError
from app.launcher import core, engine_process

ROOT = Path(__file__).resolve().parents[2]


def _child(tmp_path, body: str) -> list[str]:
    script = tmp_path / "child.py"
    script.write_text(textwrap.dedent(body), encoding="utf-8")
    return [sys.executable, str(script)]


HELLO = '{"clinicsafeai_engine": {"host": "127.0.0.1", "port": 61234, "token": "t0k3n-synthetic", "contract_version": "0.5.0"}}'


def test_d40_the_window_gets_the_status_lines_and_then_the_address(tmp_path):
    command = _child(tmp_path, f"""
        import json, sys
        print(json.dumps({{"clinicsafeai_status": "Checking this computer"}}), flush=True)
        print(json.dumps({{"clinicsafeai_status": "Loading the models"}}), flush=True)
        print({HELLO!r}, flush=True)
        sys.stdin.read()                       # until the window lets go
        open({str(tmp_path / "stopped")!r}, "w").write("yes")
    """)
    seen = []
    engine = engine_process.EngineProcess(command=command, status=seen.append)
    engine.start()
    assert seen == ["Checking this computer", "Loading the models"]
    assert engine.url() == "http://127.0.0.1:61234/#token=t0k3n-synthetic"
    engine.stop()
    assert (tmp_path / "stopped").read_text() == "yes"          # it stopped when its pipe closed
    assert engine.proc.poll() is not None


def test_d40_a_start_up_refusal_from_the_engine_is_shown_as_it_is(tmp_path):
    message = "ClinicSafeAI can't start: this computer's disk is not encrypted."
    command = _child(tmp_path, f"""
        import json
        print(json.dumps({{"clinicsafeai_error": {{"code": 4, "message": {message!r}}}}}), flush=True)
    """)
    engine = engine_process.EngineProcess(command=command, status=lambda m: None)
    with pytest.raises(StartError) as caught:
        engine.start()
    assert (caught.value.code, caught.value.message) == (4, message)


def test_d40_an_engine_that_ends_without_an_address_is_a_plain_refusal(tmp_path):
    command = _child(tmp_path, "import sys; sys.exit(9)\n")
    engine = engine_process.EngineProcess(command=command, status=lambda m: None)
    with pytest.raises(StartError) as caught:
        engine.start()
    assert caught.value.code == 1 and "unexpected" in caught.value.message


def test_d40_an_engine_that_never_answers_is_stopped(tmp_path, monkeypatch):
    monkeypatch.setattr(engine_process, "START_SECONDS", 1.0)
    monkeypatch.setattr(engine_process, "FIRST_LINE_SECONDS", 1.0)
    command = _child(tmp_path, "import time; time.sleep(60)\n")
    engine = engine_process.EngineProcess(command=command, status=lambda m: None)
    began = time.monotonic()
    with pytest.raises(StartError):
        engine.start()
    assert time.monotonic() - began < 20 and engine.proc.poll() is not None


def test_d40_lines_that_are_not_the_engines_are_ignored(tmp_path):
    command = _child(tmp_path, f"""
        import sys
        print("a library's own message", flush=True)
        print({HELLO!r}, flush=True)
        sys.stdin.read()
    """)
    engine = engine_process.EngineProcess(command=command, status=lambda m: None)
    engine.start()
    assert engine.url().endswith("#token=t0k3n-synthetic")
    engine.stop()


def _engine(tmp_path, *after: str) -> engine_process.EngineProcess:
    """A stand-in engine that has given its address and then prints these lines."""
    later = "\n".join(f"        print({line!r}, flush=True)" for line in after)
    engine = engine_process.EngineProcess(status=lambda m: None, command=_child(tmp_path, f"""
        import sys
        print({HELLO!r}, flush=True)
{later}
        sys.stdin.read()
    """))
    engine.start()
    return engine


def test_d58_the_address_comes_first_and_the_window_hears_when_the_models_are_loaded(tmp_path):
    engine = _engine(tmp_path, '{"clinicsafeai_status": "Loading the models"}', '{"clinicsafeai_ready": true}')
    assert engine.url().endswith("#token=t0k3n-synthetic")
    engine.wait_ready()
    assert engine.proc.poll() is None                               # still serving
    engine.stop()


def test_d58_a_model_that_cannot_be_verified_ends_the_engine_after_the_screen_showed(tmp_path):
    message = "ClinicSafeAI can't start: the checking models are missing or have changed."
    engine = _engine(tmp_path, json.dumps({"clinicsafeai_error": {"code": 3, "message": message}}))
    with pytest.raises(StartError) as caught:
        engine.wait_ready()
    assert (caught.value.code, caught.value.message) == (3, message)
    assert engine.proc.poll() is not None


def test_d58_closing_the_window_while_the_models_load_is_no_failure(tmp_path):
    engine = _engine(tmp_path)
    ended = []
    waiting = threading.Thread(target=lambda: ended.append(engine.wait_ready()))
    waiting.start()
    engine.stop()
    waiting.join(20)
    assert ended == [None]


def test_d40_the_child_is_the_same_app_with_its_own_option():
    frozen = engine_process.child_command(rules_only=True, frozen=True, executable="C:/Apps/ClinicSafeAI.exe")
    assert frozen == ["C:/Apps/ClinicSafeAI.exe", "--engine-child", "--rules-only"]
    source = engine_process.child_command(rules_only=False, frozen=False, executable="python")
    assert source == ["python", "-m", "app.launcher", "--engine-child"]


class FakeDesk:
    def __init__(self, out_lines):
        self.out_lines, self.stopped = out_lines, False

    def start(self, out=None, ui=True, open_browser=False):
        print(HELLO, file=out, flush=True)
        return 61234

    def wait_ready(self):
        pass

    def stop(self):
        self.stopped = True


def test_d40_the_engine_child_reports_on_its_pipe_and_stops_when_it_closes(monkeypatch, capsys):
    desk = FakeDesk([])

    def prepare(rules_only, status, wait):
        status("Checking this computer")
        return desk

    monkeypatch.setattr(core, "prepare", prepare)
    monkeypatch.setattr(sys, "stdin", open(os.devnull, encoding="utf-8"))    # the window let go at once
    assert core.main(["--engine-child"]) == 0
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert lines[0] == {"clinicsafeai_status": "Starting"}                 # before anything is loaded
    assert lines[1] == {"clinicsafeai_status": "Checking this computer"}
    assert lines[2]["clinicsafeai_engine"]["port"] == 61234 and desk.stopped


def test_d40_the_engine_child_reports_a_refusal(monkeypatch, capsys):
    def prepare(rules_only, status, wait):
        raise StartError("ClinicSafeAI can't start: the models are missing.", 3)

    monkeypatch.setattr(core, "prepare", prepare)
    assert core.main(["--engine-child"]) == 3
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == {
        "clinicsafeai_error": {"code": 3, "message": "ClinicSafeAI can't start: the models are missing."}}


def test_d58_the_engine_child_says_when_it_is_ready_or_why_not(monkeypatch, capsys):
    """The pipe stays open here until the engine has said how loading the models ended."""
    for failure, last in ((None, {"clinicsafeai_ready": True}),
                          (StartError("ClinicSafeAI can't start: the checking models have changed.", 3),
                           {"clinicsafeai_error": {"code": 3, "message": "ClinicSafeAI can't start: the checking models "
                                                                         "have changed."}})):
        desk = FakeDesk([])
        ours, windows = os.pipe()

        def wait_ready(failure=failure, windows=windows):
            threading.Timer(0.2, os.close, [windows]).start()               # the window lets go
            if failure is not None:
                raise failure

        desk.wait_ready = wait_ready
        monkeypatch.setattr(core, "prepare", lambda rules_only, status, wait, desk=desk: desk)
        monkeypatch.setattr(sys, "stdin", open(ours, encoding="utf-8"))
        core.main(["--engine-child"])
        lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
        assert [next(iter(line)) for line in lines[:2]] == ["clinicsafeai_status", "clinicsafeai_engine"]
        assert lines[2] == last and desk.stopped


@pytest.mark.parametrize("windowed", [False, True])
def test_d58_the_real_engine_gets_ready_while_the_window_holds_its_pipe(tmp_path, monkeypatch, windowed):
    """The engine as the app starts it, with the real detectors (rules only), not a stand-in. On Windows its models
    never finished loading while it waited on the pipe with a read: the first Windows build of 1.6.0 stopped at its window,
    and every other test used a stand-in for this process. `windowed` is a program without a console, as the built app is."""
    python = Path(sys.executable)
    if windowed:
        python = python.with_name("pythonw.exe")
        if not python.is_file():
            pytest.skip("only Windows has a Python without a console")
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<div id=root></div>", encoding="utf-8")
    script = tmp_path / "engine.py"
    script.write_text(textwrap.dedent(f"""
        import sys
        from pathlib import Path
        sys.path.insert(0, {str(ROOT)!r})
        from app.engine import desktop, main
        desktop.UI_DIST = main.UI_DIST = Path({str(tmp_path / "ui")!r})
        from app.launcher import core
        sys.exit(core.main(["--engine-child", "--rules-only"]))
    """), encoding="utf-8")
    for name in ("CI", "DEID_DEV_UNVERIFIED_MODELS", "DEID_DEV_ALLOW_UNENCRYPTED_DISK", "DEID_DEV_MEMORY_KEYSTORE"):
        monkeypatch.setenv(name, "true" if name == "CI" else "1")
    monkeypatch.setenv("CLINICSAFEAI_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(engine_process, "START_SECONDS", 150.0)
    engine = engine_process.EngineProcess(command=[str(python), str(script)])
    engine.start()
    try:
        engine.wait_ready()
        assert engine.proc.poll() is None                           # still serving, still waiting
    finally:
        engine.stop()
    assert engine.proc.poll() == 0                                  # it ended by itself once the pipe closed


def test_d40_the_window_process_never_loads_the_detectors():
    """The point of the split: torch and spaCy stay out of the process that shows the window."""
    code = ("import sys; import app.launcher.native, app.launcher.engine_process; "
            "heavy = [m for m in ('torch', 'spacy', 'gliner2', 'transformers', 'deid.engine') if m in sys.modules]; "
            "print(','.join(heavy))")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    assert done.stdout.strip() == ""


def test_d40_a_replaced_stdout_is_not_treated_as_missing(monkeypatch):
    # Found on Windows: once quiet_streams() had stood in for a missing stdout, the engine child
    # kept writing to the process's own handle even after stdout was replaced (a capture, a pipe).
    monkeypatch.setattr(sys, "stdout", None)
    core.quiet_streams()
    assert core._missing("stdout")
    monkeypatch.setattr(sys, "stdout", io.StringIO())
    assert not core._missing("stdout")
