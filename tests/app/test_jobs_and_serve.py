"""Job store, adapter registry, launch token and the desktop start-up handshake (R1.2, R4.5, R5.3)."""

import io
import json
import re
import threading

import httpx
import pytest

from app.engine import auth
from app.engine.jobs import InvalidTransition, JobStore
from app.engine.main import serve
from app.engine.registry import Registry
from contracts import JobState

from .conftest import ReferenceTxtAdapter


def test_r4_5_job_store_enforces_the_contract_transitions():
    store = JobStore()
    job = store.create("txt")
    assert job.state is JobState.DRAFT and store.get(job.job_id) is job
    store.transition(job, JobState.DETECTED)
    store.transition(job, JobState.BLOCKED)
    for state in JobState:
        with pytest.raises(InvalidTransition):
            store.transition(job, state)            # a blocked job is never released
    fresh = store.create("txt")
    with pytest.raises(InvalidTransition):
        store.transition(fresh, JobState.APPROVED)
    assert store.delete(job.job_id) is True and store.get(job.job_id) is None
    assert store.delete(job.job_id) is False


def test_r5_3_export_names_are_neutral_and_numbered():
    store = JobStore()
    names = [store.next_export_name("md"), store.next_export_name("txt")]
    assert all(re.fullmatch(r"deidentified_\d{4}-\d{2}-\d{2}_\d{4}\.(md|txt)", n) for n in names)
    assert names[0].endswith("_0001.md") and names[1].endswith("_0002.txt")


def test_registry_picks_the_adapter_by_file_extension_only():
    registry = Registry()
    adapter = ReferenceTxtAdapter()
    registry.register(adapter)
    assert registry.adapter_for("Gonzalez Maria.TXT") is adapter
    assert registry.adapter_for("note.pdf") is None and registry.adapter_for("txt") is None
    assert registry.adapter_for("") is None and registry.adapter_for(None) is None
    with pytest.raises(TypeError):
        registry.register(object())


def test_launch_token_is_random_and_compared_exactly():
    a, b = auth.new_token(), auth.new_token()
    assert a != b and len(a) >= 43
    assert auth.authorized(f"Bearer {a}", a)
    for header in (None, "", a, f"bearer{a}", f"Bearer {b}", f"Bearer {a} ", f"Basic {a}"):
        assert not auth.authorized(header, a)


def test_r1_2_engine_starts_on_loopback_and_prints_one_handshake_line(make_client):
    app = make_client().app
    out = io.StringIO()
    token = "handshake-token-" + "y" * 32
    app.state.service.token = token
    server = serve(app, token, out=out, start=False)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        assert server.ready.wait(timeout=20)
        lines = out.getvalue().splitlines()
        assert len(lines) == 1
        hello = json.loads(lines[0])["clinicsafeai_engine"]
        assert hello["token"] == token and hello["host"] == "127.0.0.1" and 1024 < hello["port"] < 65536
        assert {s.getsockname()[0] for srv in server.servers for s in srv.sockets} == {"127.0.0.1"}
        base = f"http://127.0.0.1:{hello['port']}"
        ok = httpx.get(f"{base}/v1/health", headers={"Authorization": f"Bearer {token}"}, timeout=10)
        assert ok.status_code == 200 and "server" not in ok.headers
        assert httpx.get(f"{base}/v1/health", timeout=10).status_code == 401
    finally:
        server.should_exit = True
        thread.join(timeout=20)
    assert not thread.is_alive()
