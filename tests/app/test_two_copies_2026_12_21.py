"""Two copies of the app on one computer (R1.1, D-56): the app takes up to a minute to start, and a
second double-click is how people answer that. Synthetic data only."""

from types import SimpleNamespace

from app.engine.workspace import HistoryStore
from app.launcher import core, native
from app.launcher.single import SingleInstance

RESULT = SimpleNamespace(findings=[], gate="PASS", gate_reasons={})


def test_d35_history_keeps_what_both_copies_wrote(tmp_path):
    path = tmp_path / "history.json"
    one, two = HistoryStore(path), HistoryStore(path)
    first = one.start("job-1", "txt", RESULT, "1.5.1", "NEEDS_REVIEW")
    second = two.start("job-2", "csv", RESULT, "1.5.1", "NEEDS_REVIEW")
    one.update("job-1", state="APPROVED", approved=True)
    assert {r["task_id"] for r in HistoryStore(path).list()} == {first, second}
    assert {r["task_id"] for r in one.list()} == {r["task_id"] for r in two.list()} == {first, second}


def test_d35_cleared_history_stays_cleared_for_both(tmp_path):
    path = tmp_path / "history.json"
    one, two = HistoryStore(path), HistoryStore(path)
    one.start("job-1", "txt", RESULT, "1.5.1", "NEEDS_REVIEW")
    assert two.clear() == 1
    assert one.list() == [] and HistoryStore(path).list() == []


def test_d35_history_goes_on_in_memory_when_the_disk_is_full(tmp_path, monkeypatch):
    from app.engine import workspace

    store = HistoryStore(tmp_path / "history.json")

    def full(path, payload):
        raise OSError("no space left")

    monkeypatch.setattr(workspace, "_write_atomic", full)
    task = store.start("job-1", "txt", RESULT, "1.5.1", "NEEDS_REVIEW")
    assert [r["task_id"] for r in store.list()] == [task]


def test_r1_1_only_one_copy_holds_the_place(tmp_path):
    first, second = SingleInstance(tmp_path / "app.lock"), SingleInstance(tmp_path / "app.lock")
    assert first.acquire(wait=0) is True
    assert second.acquire(wait=0) is False
    first.release()
    assert second.acquire(wait=0) is True
    second.release()


def test_r1_1_a_place_that_cannot_be_marked_never_stops_the_app(tmp_path):
    (tmp_path / "file").write_text("")
    assert SingleInstance(tmp_path / "file" / "app.lock").acquire(wait=0) is True


def test_r1_1_a_second_launch_says_so_and_opens_no_window(tmp_path, monkeypatch):
    said, opened = [], []
    monkeypatch.setattr(core, "INSTANCE_FILE", tmp_path / "app.lock")
    monkeypatch.setattr(core, "INSTANCE_WAIT_SECONDS", 0)
    monkeypatch.setattr(core, "show_window_problem", said.append)
    monkeypatch.setattr(native, "available", lambda: True)
    monkeypatch.setattr(native, "run_native", lambda **options: opened.append(options) or 0)
    held = SingleInstance(tmp_path / "app.lock")
    assert held.acquire(wait=0)
    assert core.main([]) == 8
    assert opened == [] and "already open" in said[0]
    held.release()
    assert core.main([]) == 0 and len(opened) == 1
