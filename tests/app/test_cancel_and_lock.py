"""F-41: a file closed by Lock, Quit or a cancel is DISCARDED in History, and one whose check was stopped leaves
nothing in the engine or the vault."""

import threading

import pytest

from .conftest import NOTE, upload


def history(client):
    return client.app.state.service.history.list()


def leftovers(client, jid):
    """What the engine and the vault still hold of a file."""
    service = client.app.state.service
    codes = [token for token, documents in service.vault._documents.items() if jid in documents]
    return [jid] * (jid in service.engine._jobs), codes


def test_f41_a_file_closed_by_quitting_is_discarded(make_client):
    client = make_client()
    with client:                                             # leaving it is the app quitting
        jid = upload(client).json()["job_id"]
    assert client.app.state.service.jobs.get(jid) is None
    assert [record["state"] for record in history(client)] == ["DISCARDED"]


def test_f41_the_lock_discards_in_history(client):
    upload(client)
    upload(client)
    client.app.state.service._close_files()
    assert [record["state"] for record in history(client)] == ["DISCARDED", "DISCARDED"]


@pytest.mark.parametrize("stop", ["delete", "lock"])
@pytest.mark.parametrize("moment", ["before_codes", "after_codes", "after_check"])
def test_f41_a_check_stopped_at_any_moment_leaves_nothing(make_client, vault, stop, moment):
    client = make_client()
    service = client.app.state.service
    engine, seen = service.engine, []

    def interrupt(job_id):
        if seen:
            return
        seen.append(job_id)
        if stop == "delete":
            service.delete_job(job_id, {})
        else:
            with service._admission:
                service._close_files()

    token_for, process = vault.token_for, engine.process_document

    def patched_process(doc, progress=None):
        if moment == "before_codes":
            worker = threading.Thread(target=interrupt, args=(doc.job_id,))
            worker.start()
            worker.join()
        result = process(doc, progress)
        if moment == "after_check":
            interrupt(doc.job_id)
        return result

    def patched_token(category, value, doc_id):
        token = token_for(category, value, doc_id)
        if moment == "after_codes":
            interrupt(doc_id)
        return token

    engine.process_document, vault.token_for = patched_process, patched_token
    answer = client.post("/v1/jobs?wait=false", files={"file": ("a.txt", NOTE.encode(), "text/plain")})
    assert answer.status_code == 202
    jid = answer.json()["job_id"]
    for _ in range(500):
        if seen and (service._worker is None or not service._queue):
            break
        threading.Event().wait(0.01)
    threading.Event().wait(0.3)
    assert seen and service.jobs.get(jid) is None
    assert leftovers(client, jid) == ([], [])
    assert not vault._values
    assert all(record["state"] == "DISCARDED" for record in history(client))


def test_f41_a_stopped_check_keeps_the_codes_other_files_have(make_client, vault):
    client = make_client()
    upload(client)
    codes = dict(vault._values)
    engine = client.app.state.service.engine
    process = engine.process_document

    def stopped(doc, progress=None):
        result = process(doc, progress)
        client.app.state.service.jobs.get(doc.job_id).cancelled = True
        return result

    engine.process_document = stopped
    with pytest.raises(Exception):
        client.app.state.service.create_job("b.txt", (NOTE + "Seen with Dr. Priya Natarajan.\n").encode(), {})
    assert codes and vault._values == codes
