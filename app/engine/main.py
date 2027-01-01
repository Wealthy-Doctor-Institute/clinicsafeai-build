"""Local engine API: the routes of contracts/api/openapi.yaml under /v1 (spec section 10).

Desktop mode only for now: the server binds to 127.0.0.1 on a random free port and every request
needs the per-launch bearer token (R1.2, CLAUDE.md invariant 10). Server mode (TLS, sign-in, MFA)
is added in M5 and is refused until then.

Rules kept in this file:
- one audit event per call, allow-listed fields only (SEC-3);
- request and response bodies are never logged, and invalid input is never echoed back;
- uploads stay in memory, never in a temporary file (invariant 4);
- every response is marked `Cache-Control: no-store`;
- no route exists outside the contract (no documentation or schema pages). The one exception is
  the review screen itself (`--ui`): the built files of app/ui, served read-only (GET and HEAD) to
  this computer with a strict content security policy. They hold no patient data, need no token
  and write no audit event; every /v1 call still needs the token and is audited.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import re
import sys
import threading
import time
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from contracts import VaultError, VaultState
from deid import audit

from . import launch
from .auth import authorized
from .problems import Problem, unexpected
from .registry import Registry
from .service import MEDIA_TYPES, EngineService

HOST = "127.0.0.1"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024          # provisional until the spec sets a limit
_FORM_OVERHEAD = 64 * 1024                    # multipart boundaries and part headers
_EVENTS = {"health": "health", "create_job": "deidentify", "get_job": "job_status", "delete_job": "job_deleted",
           "get_view": "view", "resolve_finding": "decision", "add_finding": "finding_added", "add_edit": "wording_edited",
           "get_risk": "table_risk", "coarsen": "wording_edited", "get_word_lists": "word_lists",
           "put_word_lists": "word_lists_changed",
           "get_page": "page_view", "add_area": "area_added", "remove_area": "area_removed",
           "approve": "approve", "withdraw_approval": "approval_withdrawn", "export": "download",
           "report": "report", "report_pdf": "report",
           "restore": "restore", "restore_file": "restore",
           "get_vault": "vault_status", "vault_setup": "vault_setup", "vault_unlock": "vault_unlock",
           "vault_sign_in": "sign_in", "vault_password": "password_changed",
           "vault_lock": "vault_lock", "vault_pin": "vault_pin", "vault_recover": "vault_recover",
           "vault_retention": "vault_retention", "delete_patient": "patient_deleted",
           "get_session": "session", "get_connection": "connection", "join_clinic": "connection_changed",
           "leave_clinic": "connection_changed", "bring_names": "names_brought",
           "get_server_setup": "connection", "start_server_setup": "server_setup",
           # workspace (contract 0.4.0)
           "get_history": "history", "clear_history": "history_cleared", "history_audit": "audit_report",
           "get_preferences": "preferences", "put_preferences": "preferences_changed",
           "start_testlab": "testlab", "get_testlab": "testlab_status", "testlab_sample": "testlab_sample"}
_HEADERS = {
    "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
                                "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'none'; "
                                "form-action 'none'; frame-ancestors 'none'"),
}
UI_DIST = Path(__file__).resolve().parents[1] / "ui" / "dist"


_HOST_HEADER = re.compile(r"(?P<name>[^\[\]:@/\\?#\s]+|\[[0-9A-Fa-f:.]+\])(?::[0-9]{1,5})?")


def host_named(request: Request) -> str | None:
    """The host the request says it is for, without the port, or None for a header that is not one host. Read from
    the raw header: `request.url` puts the server's own address where the header is malformed (F-32)."""
    values = request.headers.getlist("host")
    match = _HOST_HEADER.fullmatch(values[0]) if len(values) == 1 else None
    return match["name"] if match else None


def _problem_response(problem: Problem, request: Request) -> JSONResponse:
    request.state.audit["reason"] = problem.code
    headers = {"WWW-Authenticate": "Bearer"} if problem.status == 401 else None
    return JSONResponse(problem.body(), status_code=problem.status, headers=headers)


class _Gatekeeper(BaseHTTPMiddleware):
    """Host check, bearer token, error handling and the audit event for every call."""

    async def dispatch(self, request: Request, call_next):
        service: EngineService = request.app.state.service
        request.state.service, request.state.audit = service, {}
        path, known = request.scope["path"], host_named(request) in ALLOWED_HOSTS
        screen = (request.app.state.ui and request.method in ("GET", "HEAD")
                  and not (path == "/v1" or path.startswith("/v1/")))
        if screen and known:
            response = await call_next(request)       # review screen files: no PHI, no token, no audit
            response.headers.update(_HEADERS)
            return response
        try:
            if not known:
                response = _problem_response(Problem("bad_host"), request)
            elif not authorized(request.headers.get("authorization"), service.token):
                response = _problem_response(Problem("unauthorized"), request)
            elif _goes_to_the_clinic(request):
                response = await _pass_on(request)
            else:
                service.record_activity()
                response = await call_next(request)
        except Problem as problem:
            response = _problem_response(problem, request)
        except Exception as exc:                 # never let an error message reach a log or a response
            request.state.audit["error_type"] = type(exc).__name__
            response = _problem_response(unexpected(exc), request)
        response.headers.update(_HEADERS)

        fields = request.state.audit
        endpoint = request.scope.get("endpoint")
        event = "passed_on" if endpoint is None and known and _goes_to_the_clinic(request) else _EVENTS.get(
            getattr(endpoint, "__name__", ""), "api_error")
        if response.status_code == 401:
            event = "access_denied"
        status = response.status_code
        outcome = "ok" if status < 400 else "denied" if status in (401, 403) else "error" if status >= 500 else "refused"
        write = request.app.state.refusals.event if fields.get("reason") in audit.NOT_LET_IN else audit.event
        write(event, outcome=outcome, user_id="local", request_id=audit.new_id(), **fields)
        return response


def _goes_to_the_clinic(request: Request) -> bool:
    """Whether this app is joined to a clinic's server, which then answers all but the joining itself (D-62)."""
    connection = request.app.state.connection
    own = request.url.path == "/v1/connection" or request.url.path.startswith("/v1/connection/")
    return connection is not None and connection.active and not own


async def _pass_on(request: Request) -> Response:
    """The call, made on the clinic's server. What went through it is in the server's audit log, by person."""
    limit, chunks, size = request.app.state.max_upload_bytes + _FORM_OVERHEAD, [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise Problem("file_too_large")
        chunks.append(chunk)
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    answer = await run_in_threadpool(request.app.state.connection.pass_on, request.method, target,
                                     dict(request.headers), b"".join(chunks))
    return Response(answer.body, status_code=answer.status, headers=dict(answer.headers))


IDLE_CHECK_SECONDS = 15


CLEAN_UP_AGAIN_SECONDS = 3600                # after a clean-up that failed


async def _watched(event: str, reason: str, work) -> bool:
    """One task of the watch below, written to the audit log when it did something. False when it failed: that must not end
    the watch, or the vault would stay open for good (D-71)."""
    who = {"reason": reason, "user_id": "local", "request_id": audit.new_id()}
    try:
        fields = await run_in_threadpool(work)
    except Exception as exc:
        audit.event(event, outcome="error", error_type=type(exc).__name__, **who)
        return False
    if fields is not None:
        audit.event(event, outcome="ok", **who, **fields)
    return True


async def _lock_when_idle(service: EngineService, refusals: audit.Refusals) -> None:
    """SEC-7: lock the vault once nobody has used the screen for service.idle_lock_seconds. R7.4: clean it by age once a day
    while it stays open."""
    clean_up_from = 0.0
    while True:
        await asyncio.sleep(IDLE_CHECK_SECONDS)
        refusals.settle()
        await _watched("vault_lock", "idle", service.lock_if_idle)
        if time.monotonic() >= clean_up_from and not await _watched("vault_retention", "daily", service.clean_up_if_due):
            clean_up_from = time.monotonic() + CLEAN_UP_AGAIN_SECONDS


@contextlib.asynccontextmanager
async def _lifespan(app: Starlette):
    watcher = asyncio.create_task(_lock_when_idle(app.state.service, app.state.refusals))
    try:
        yield
    finally:
        watcher.cancel()
        await run_in_threadpool(app.state.service.close)         # Quit: no file stays open in History
        app.state.refusals.settle(closing=True)


# -- request parsing ---------------------------------------------------------------------------
_MISSING = object()


# A JSON body holds at most a restore text (1,000,000 characters, up to 4 bytes each in UTF-8) or a
# word list: anything larger is refused before it is read (SEC-10).
MAX_JSON_BYTES = 8 * 1024 * 1024


async def _bounded_body(request: Request) -> bytes:
    if hasattr(request, "_body"):
        return request._body
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > MAX_JSON_BYTES:
        raise Problem("text_too_long")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_JSON_BYTES:
            raise Problem("text_too_long")
        chunks.append(chunk)
    request._body = b"".join(chunks)         # read once; Starlette answers later reads from here
    return request._body


async def _json_object(request: Request) -> dict:
    """The JSON object a request holds.

    Half a Unicode character, as in a text cut in the middle of an emoji, cannot be written out again: it becomes
    the usual mark for a sign that cannot be read, and the rest of the text is kept.

    Raises:
        Problem: `invalid_request` when it is no JSON object, `text_too_long` when it is too large.
    """
    raw = await _bounded_body(request)
    try:
        body = json.loads(raw)
        if b"\\ud" in raw.lower():
            whole = json.dumps(body, ensure_ascii=False).encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
            body = json.loads(whole)
    except ValueError:
        raise Problem("invalid_request") from None
    if not isinstance(body, dict):
        raise Problem("invalid_request")
    return body


async def _json(request: Request, **spec) -> dict:
    """Read a JSON object and check each field: `name=(type or tuple of allowed values, default)`.
    A default of _MISSING makes the field required. Nothing from the body is quoted on failure."""
    body = await _json_object(request)
    out = {}
    for name, (kind, default) in spec.items():
        value = body.get(name, default)
        if value is _MISSING:
            raise Problem("invalid_request")
        if value is None and default is None:
            out[name] = None
            continue
        if isinstance(kind, tuple):
            valid = isinstance(value, str) and value in kind
        elif kind is int:
            valid = isinstance(value, int) and not isinstance(value, bool)
        else:
            valid = isinstance(value, kind)
        if not valid:
            raise Problem("invalid_request")
        out[name] = value
    return out


async def _upload(request: Request, limit: int, fields: tuple[str, ...] = ()) -> tuple[str | None, bytes, dict]:
    """The one uploaded file, kept in memory (invariant 4), and the named text fields."""
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        raise Problem("invalid_request") from None
    if declared > limit + _FORM_OVERHEAD:
        raise Problem("file_too_large")
    try:
        form = await request.form(max_files=1, max_fields=1 + len(fields))
    except Exception:
        raise Problem("invalid_request") from None
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise Problem("invalid_request")
    values = {}
    for name in fields:
        value = form.get(name)
        if value is not None and not isinstance(value, str):
            raise Problem("invalid_request")
        values[name] = value
    data = await upload.read()
    if len(data) > limit:
        raise Problem("file_too_large")
    return upload.filename, data, values


def _call(request: Request, method, *args):
    return run_in_threadpool(method, *args, request.state.audit)


# -- routes ------------------------------------------------------------------------------------
async def health(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.health))


async def create_job(request: Request) -> Response:
    name, data, values = await _upload(request, request.app.state.max_upload_bytes, ("origin",))
    origin = values["origin"] or "file"
    if origin not in ("file", "paste"):          # paste: text the physician pasted, sent as a .txt file (D-35)
        raise Problem("invalid_request")
    wait = request.query_params.get("wait", "true")
    if wait not in ("true", "false"):
        raise Problem("invalid_request")
    service = request.state.service
    job = await run_in_threadpool(service.create_job, name, data, request.state.audit, origin, wait == "true")
    if wait == "true" and await request.is_disconnected():      # nobody has its id: it could never be closed
        await run_in_threadpool(service.abandon, job["job_id"])
    return JSONResponse(job, status_code=201 if wait == "true" else 202)


async def get_job(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.get_job, request.path_params["job_id"]))


async def delete_job(request: Request) -> Response:
    await _call(request, request.state.service.delete_job, request.path_params["job_id"])
    return Response(status_code=204)


async def get_view(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.view, request.path_params["job_id"]))


async def get_page(request: Request) -> Response:
    version = request.query_params.get("version", "shared")
    if version not in ("original", "shared", "download"):
        raise Problem("invalid_request")
    try:
        page = int(request.path_params["page"])
    except ValueError:
        raise Problem("page_not_found") from None
    data = await _call(request, request.state.service.page_image, request.path_params["job_id"], page, version)
    return Response(data, media_type="image/png")


async def add_area(request: Request) -> Response:
    body = await _json(request, page=(int, _MISSING), box=(list, _MISSING))
    return JSONResponse(await _call(request, request.state.service.add_area, request.path_params["job_id"],
                                    body["page"], body["box"]))


async def remove_area(request: Request) -> Response:
    params = request.path_params
    return JSONResponse(await _call(request, request.state.service.remove_area, params["job_id"], params["area_id"]))


async def resolve_finding(request: Request) -> Response:
    body = await _json(request, action=(("remove", "keep", "undo", "reopen", "retype"), _MISSING),
                       category=(str, None), scope=(("one", "same"), "one"), remember=(bool, False))
    if body["action"] == "retype" and body["category"] is None:
        raise Problem("invalid_request")
    params = request.path_params
    service = request.state.service
    return JSONResponse(await run_in_threadpool(service.resolve_finding, params["job_id"], params["finding_id"],
                                                body["action"], request.state.audit, body["category"],
                                                body["scope"], body["remember"]))


async def add_finding(request: Request) -> Response:
    body = await _json(request, unit_id=(str, None), start=(int, None), end=(int, None), page=(int, None),
                       box=(list, None), category=(str, _MISSING), everywhere=(bool, False))
    service = request.state.service
    jid = request.path_params["job_id"]
    if body["page"] is not None and body["box"] is not None and body["unit_id"] is None:   # a box on a page (0.8.0)
        return JSONResponse(await run_in_threadpool(service.add_finding_on_page, jid, body["page"], body["box"],
                                                    body["category"], request.state.audit, body["everywhere"]))
    if body["unit_id"] is None or body["start"] is None or body["end"] is None:
        raise Problem("invalid_request")
    return JSONResponse(await run_in_threadpool(service.add_finding, jid, body["unit_id"], body["start"], body["end"],
                                                body["category"], request.state.audit, body["everywhere"]))


async def add_edit(request: Request) -> Response:
    body = await _json(request, unit_id=(str, _MISSING), start=(int, _MISSING), end=(int, _MISSING),
                       text=(str, _MISSING))
    service = request.state.service
    return JSONResponse(await run_in_threadpool(service.add_edit, request.path_params["job_id"], body["unit_id"],
                                                body["start"], body["end"], body["text"], request.state.audit))


async def get_risk(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.table_risk, request.path_params["job_id"]))


async def coarsen(request: Request) -> Response:
    body = await _json(request, sheet=(int, _MISSING), column=(int, _MISSING),
                       action=(("age_band", "decade", "drop"), _MISSING))
    service = request.state.service
    return JSONResponse(await run_in_threadpool(service.coarsen, request.path_params["job_id"], body["sheet"],
                                                body["column"], body["action"], request.state.audit))


async def get_word_lists(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.word_lists))


async def put_word_lists(request: Request) -> Response:
    body = await _json(request, always=(list, _MISSING), never=(list, _MISSING), remembered=(list, None), version=(str, None))
    if body["remembered"] is None:
        body.pop("remembered")                   # absent: nothing remembered changes (contract 0.12.0)
    service = request.state.service
    return JSONResponse(await run_in_threadpool(service.set_word_lists, body, request.state.audit))


async def approve(request: Request) -> Response:
    body = await _json(request, attestation=(bool, _MISSING))
    return JSONResponse(await _call(request, request.state.service.approve, request.path_params["job_id"],
                                    body["attestation"]))


async def withdraw_approval(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.withdraw_approval, request.path_params["job_id"]))


async def export(request: Request) -> Response:
    body = await _json(request, format=(tuple(MEDIA_TYPES), _MISSING), header=(bool, False))
    data, name, media_type = await _call(request, request.state.service.export,
                                         request.path_params["job_id"], body["format"], body["header"])
    text = media_type.startswith("text/")
    return Response(data, media_type=f"{media_type}; charset=utf-8" if text else media_type,
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def report(request: Request) -> Response:
    variant = request.query_params.get("variant", "summary")
    if variant not in ("summary", "detailed"):
        raise Problem("invalid_request")
    return JSONResponse(await _call(request, request.state.service.report, request.path_params["job_id"], variant))


async def report_pdf(request: Request) -> Response:
    data, name = await _call(request, request.state.service.report_pdf, request.path_params["job_id"])
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def restore(request: Request) -> Response:
    body = await _json(request, text=(str, _MISSING), pin=(str, None))
    return JSONResponse(await _call(request, request.state.service.restore, body["text"], body["pin"]))


async def restore_file(request: Request) -> Response:
    """A file with the names put back, in the same type (contract 0.4.0). Patient data: the bytes
    go to the browser only, which saves them where the physician chooses."""
    name, data, fields = await _upload(request, request.app.state.max_upload_bytes, ("pin",))
    out, file_name, media_type, restored, unknown = await _call(
        request, request.state.service.restore_file, name, data, fields["pin"])
    return Response(out, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{file_name}"',
        "X-Restored-Count": str(restored), "X-Unknown-Count": str(unknown)})


# -- vault (contract 0.2.0). PINs, passphrases and patient codes are never logged or echoed. ------
_ANY = object   # validated by the vault itself, so a wrong type gets the vault's own error code


async def get_vault(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.vault_status))


async def vault_setup(request: Request) -> Response:
    body = await _json(request, password=(str, _MISSING), pin=(str, _MISSING), retention_days=(_ANY, _MISSING))
    out = await _call(request, request.state.service.vault_setup, body["password"], body["pin"], body["retention_days"])
    return JSONResponse(out, status_code=201)


async def vault_sign_in(request: Request) -> Response:
    body = await _json(request, password=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_sign_in, body["password"]))


async def vault_unlock(request: Request) -> Response:
    body = await _json(request, pin=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_unlock, body["pin"]))


async def vault_lock(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.vault_lock))


async def vault_pin(request: Request) -> Response:
    body = await _json(request, password=(str, _MISSING), new_pin=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_change_pin, body["password"], body["new_pin"]))


async def vault_password(request: Request) -> Response:
    body = await _json(request, password=(str, None), new_password=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_change_password,
                                    body["password"], body["new_password"]))


async def vault_recover(request: Request) -> Response:
    body = await _json(request, recovery_passphrase=(str, _MISSING), new_password=(str, _MISSING), new_pin=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_recover,
                                    body["recovery_passphrase"], body["new_password"], body["new_pin"]))


async def vault_retention(request: Request) -> Response:
    body = await _json(request, retention_days=(_ANY, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_set_retention, body["retention_days"]))


async def delete_patient(request: Request) -> Response:
    body = await _json(request, token=(str, _MISSING), pin=(str, _MISSING))
    return JSONResponse(await _call(request, request.state.service.vault_delete_patient,
                                    body["token"], body["pin"]))


# -- workspace (contract 0.4.0): history, preferences, Test lab --------------------------------
async def get_history(request: Request) -> Response:
    state = request.query_params.get("state") or None
    query = request.query_params.get("q") or None
    if (state is not None and len(state) > 20) or (query is not None and len(query) > 40):
        raise Problem("invalid_request")
    return JSONResponse(await _call(request, request.state.service.history_list, state, query))


async def clear_history(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.history_clear))


async def history_audit(request: Request) -> Response:
    data, name = await _call(request, request.state.service.history_audit, request.path_params["task_id"])
    return Response(data, media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# -- this computer, or the clinic's server (contract 0.16.0, D-62) ------------------------------------
async def get_session(request: Request) -> Response:
    """On this computer its own password is the way in; `mode` tells the screen so."""
    connection = request.app.state.connection
    return JSONResponse(connection.json() if connection is not None else {"mode": "computer"})


def _names_here(request: Request) -> dict:
    """Whether names are saved on this computer, apart from the clinic's, and whether a password or still the PIN of an
    earlier version opens them."""
    access = request.state.service.access
    here = access is not None and access.state() is not VaultState.NOT_SET_UP
    return {"names_here": here, **({"names_open_with": "earlier_pin" if access.unlock_with() == "earlier_pin" else "password"} if here else {})}


async def get_connection(request: Request) -> Response:
    connection = request.app.state.connection
    where = connection.json() if connection is not None else {"mode": "computer"}
    return JSONResponse({"here": False, **where, **await run_in_threadpool(_names_here, request)})


async def get_server_setup(request: Request) -> Response:
    """How far the clinic's server on this computer is (app/launcher/server_setup.py)."""
    setup = request.app.state.server_setup
    return JSONResponse(setup.json() if setup is not None else {"available": False, "state": "none"})


async def start_server_setup(request: Request) -> Response:
    """Makes this computer the clinic's server, or only asks for its set-up code. Windows asks the person for permission itself."""
    body, setup = await _json(request, what=(("install", "code"), "install")), request.app.state.server_setup
    if setup is None or not setup.available:
        raise Problem("server_not_available")
    return JSONResponse(await run_in_threadpool(setup.start, body["what"]), status_code=202)


async def bring_names(request: Request) -> Response:
    """The names saved on this computer, into the clinic's (D-65). They stay here too."""
    body, connection = await _json(request, password=(str, _MISSING)), request.app.state.connection
    access, check = request.state.service.access, request.headers.get("x-clinicsafeai-check", "")
    if connection is None or not connection.active or access is None:
        raise Problem("not_found")

    def bring():
        allowed = connection.bring_names([], check)              # asked first: no name is read for somebody who may not
        if not isinstance(allowed, dict):
            return allowed
        try:
            with access.opened_once(body["password"]) as names:
                codes = names.codes()
        except VaultError as exc:
            raise Problem.from_vault(exc) from None
        return connection.bring_names(codes, check)

    answer = await run_in_threadpool(bring)
    if isinstance(answer, dict):
        request.state.audit["entities_found"] = answer["added"]
        return JSONResponse(answer)
    return Response(answer.body, status_code=answer.status, headers=dict(answer.headers))


async def join_clinic(request: Request) -> Response:
    body = await _json(request, address=(str, _MISSING), check_code=(str, _MISSING))
    connection = request.app.state.connection
    if connection is None:
        raise Problem("not_found")
    await run_in_threadpool(connection.join, body["address"], body["check_code"])
    if request.state.service.access is not None:                 # nothing of this computer stays open behind it
        await _call(request, request.state.service.vault_lock)
        await run_in_threadpool(request.state.service.access.close)
    stop = getattr(request.state.service.engine, "stop", None)
    if callable(stop):
        stop()                                                   # the server checks the files from now on, with its own models
    return JSONResponse(connection.json())


async def leave_clinic(request: Request) -> Response:
    connection = request.app.state.connection
    if connection is None:
        raise Problem("not_found")
    await run_in_threadpool(connection.leave)
    start = getattr(request.state.service.engine, "start", None)
    if callable(start):
        start()                                                  # the models of this computer are needed again
    return JSONResponse(connection.json())


async def get_preferences(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.preferences_get))


async def put_preferences(request: Request) -> Response:
    body = await _json_object(request)
    return JSONResponse(await _call(request, request.state.service.preferences_put, body))


async def start_testlab(request: Request) -> Response:
    body = await _json(request, corpus=(("original", "holdout"), _MISSING), notes=(int, _MISSING), seed=(int, None))
    if body["seed"] is not None and not 1 <= body["seed"] <= 999_999:
        raise Problem("invalid_request")
    run = await _call(request, request.state.service.testlab_start, body["corpus"], body["notes"], body["seed"])
    return JSONResponse(run, status_code=202)


async def get_testlab(request: Request) -> Response:
    return JSONResponse(await _call(request, request.state.service.testlab_get, request.path_params["run_id"]))


async def testlab_sample(request: Request) -> Response:
    raw = await _bounded_body(request)
    body = await _json(request, corpus=(("original", "holdout"), "holdout")) if raw.strip() else {"corpus": "holdout"}
    return JSONResponse(await _call(request, request.state.service.testlab_sample, body["corpus"]))


def _on_problem(request: Request, exc: Problem) -> Response:
    return _problem_response(exc, request)


def _on_http_error(request: Request, exc: HTTPException) -> Response:
    return _problem_response(Problem("method_not_allowed" if exc.status_code == 405 else "not_found"), request)


def work_routes() -> list[Route]:
    """The routes of both modes: files, review, downloads, Restore names, history and settings. Each works on
    `request.state.service`, the files of whoever is calling."""
    job = "/v1/jobs/{job_id}"
    return [
        Route("/v1/health", health, methods=["GET"]),
        Route("/v1/jobs", create_job, methods=["POST"]),
        Route(job, get_job, methods=["GET"]),
        Route(job, delete_job, methods=["DELETE"]),
        Route(f"{job}/view", get_view, methods=["GET"]),
        Route(f"{job}/findings/{{finding_id}}", resolve_finding, methods=["POST"]),
        Route(f"{job}/findings", add_finding, methods=["POST"]),
        Route(f"{job}/edits", add_edit, methods=["POST"]),
        Route(f"{job}/risk", get_risk, methods=["GET"]),
        Route(f"{job}/risk", coarsen, methods=["POST"]),
        Route("/v1/wordlists", get_word_lists, methods=["GET"]),
        Route("/v1/wordlists", put_word_lists, methods=["PUT"]),
        Route(f"{job}/pages/{{page}}", get_page, methods=["GET"]),
        Route(f"{job}/areas", add_area, methods=["POST"]),
        Route(f"{job}/areas/{{area_id}}", remove_area, methods=["DELETE"]),
        Route(f"{job}/approve", approve, methods=["POST"]),
        Route(f"{job}/approve", withdraw_approval, methods=["DELETE"]),
        Route(f"{job}/export", export, methods=["POST"]),
        Route(f"{job}/report", report, methods=["GET"]),
        Route(f"{job}/report.pdf", report_pdf, methods=["GET"]),
        Route("/v1/restore", restore, methods=["POST"]),
        Route("/v1/restore/file", restore_file, methods=["POST"]),
        Route("/v1/history", get_history, methods=["GET"]),
        Route("/v1/history", clear_history, methods=["DELETE"]),
        Route("/v1/history/{task_id}/audit", history_audit, methods=["GET"]),
        Route("/v1/preferences", get_preferences, methods=["GET"]),
        Route("/v1/preferences", put_preferences, methods=["PUT"]),
    ]


def create_app(*, engine, vault, registry: Registry, token: str, pin_check=None, models_verified=lambda: False,
               max_upload_bytes: int = MAX_UPLOAD_BYTES, engine_version: str | None = None,
               ui_dir: Path | None = None, vault_access=None, idle_lock_seconds: float | None = None,
               history=None, preferences=None, lab_engine=None, connection=None, server_setup=None,
               drive_encrypted: bool = False) -> Starlette:
    """Build the API around a PrivacyEngine, a TokenVault and the registered format adapters.
    With `ui_dir`, the built review screen is also served at "/" (see the module docstring)."""
    if engine_version is None:
        from deid import __version__ as engine_version
    # Keep uploads in memory: Starlette moves larger parts to a temporary file on disk (invariant 4).
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, max_upload_bytes + _FORM_OVERHEAD)
    routes = work_routes() + [
        Route("/v1/session", get_session, methods=["GET"]),
        Route("/v1/connection", get_connection, methods=["GET"]),
        Route("/v1/connection", join_clinic, methods=["PUT"]),
        Route("/v1/connection", leave_clinic, methods=["DELETE"]),
        Route("/v1/connection/names", bring_names, methods=["POST"]),
        Route("/v1/connection/server", get_server_setup, methods=["GET"]),
        Route("/v1/connection/server", start_server_setup, methods=["POST"]),
        Route("/v1/vault", get_vault, methods=["GET"]),
        Route("/v1/vault/setup", vault_setup, methods=["POST"]),
        Route("/v1/vault/unlock", vault_unlock, methods=["POST"]),
        Route("/v1/vault/sign-in", vault_sign_in, methods=["POST"]),
        Route("/v1/vault/password", vault_password, methods=["POST"]),
        Route("/v1/vault/lock", vault_lock, methods=["POST"]),
        Route("/v1/vault/pin", vault_pin, methods=["POST"]),
        Route("/v1/vault/recover", vault_recover, methods=["POST"]),
        Route("/v1/vault/retention", vault_retention, methods=["PUT"]),
        Route("/v1/vault/patients/delete", delete_patient, methods=["POST"]),
        Route("/v1/testlab/runs", start_testlab, methods=["POST"]),
        Route("/v1/testlab/runs/{run_id}", get_testlab, methods=["GET"]),
        Route("/v1/testlab/sample", testlab_sample, methods=["POST"]),
    ]
    if ui_dir is not None:
        routes.append(Mount("/", app=StaticFiles(directory=ui_dir, html=True), name="ui"))
    app = Starlette(routes=routes, middleware=[Middleware(_Gatekeeper)], lifespan=_lifespan,
                    exception_handlers={Problem: _on_problem, HTTPException: _on_http_error})
    idle = {} if idle_lock_seconds is None else {"idle_lock_seconds": idle_lock_seconds}
    app.state.service = EngineService(engine, vault, registry, token, pin_check, models_verified, engine_version,
                                      vault_access, history=history, preferences=preferences, lab_engine=lab_engine,
                                      drive_encrypted=drive_encrypted, **idle)
    app.state.max_upload_bytes = max_upload_bytes
    app.state.refusals = audit.Refusals()
    app.state.ui = ui_dir is not None
    app.state.connection = connection                            # None: this app has no way to join a server
    app.state.server_setup = server_setup                        # None: it cannot make this computer one either
    return app


# -- desktop start-up --------------------------------------------------------------------------
class _Server(uvicorn.Server):
    """Prints one handshake line once the loopback port is bound, for the desktop shell (spec 4.2)."""

    def __init__(self, config: uvicorn.Config, token: str, out, ui: bool = False, open_browser: bool = False):
        super().__init__(config)
        self._token, self._out, self._ui, self._open = token, out, ui, open_browser
        self.ready = threading.Event()
        self.port = 0

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets=sockets)
        self.port = self.servers[0].sockets[0].getsockname()[1]
        launch.announce(self.port, self._token, out=self._out, ui=self._ui, open_browser=self._open)
        self.ready.set()


def serve(app: Starlette, token: str, out=None, start: bool = True, ui: bool = False,
          open_browser: bool = False) -> _Server:
    """Run the API on 127.0.0.1 with a random free port. Access logging is off: request lines are
    covered by audit events, and nothing else about a request may be written anywhere."""
    config = uvicorn.Config(app, host=HOST, port=0, access_log=False, log_level="error",
                            server_header=False, date_header=False)
    server = _Server(config, token, out if out is not None else sys.stdout, ui=ui, open_browser=open_browser)
    if start:
        server.run()
    return server


def default_registry() -> Registry:
    """The format adapters, the writers and the file restorer from documents/ (M2, D-32, D-33)."""
    from documents import (
        CsvAdapter, DocumentWriter, DocxAdapter, FileRestore, ImageAdapter, JsonAdapter, PageDownloadWriter,
        PdfAdapter, TxtAdapter, XlsxAdapter, ocr,
    )

    registry = Registry()
    for adapter in (TxtAdapter(), CsvAdapter(), DocxAdapter(), PdfAdapter(), XlsxAdapter(), JsonAdapter(),
                    ImageAdapter()):
        registry.register(adapter)
    registry.writer = DocumentWriter()
    registry.page_writer = PageDownloadWriter()
    registry.restorer = FileRestore()
    registry.ocr_available = lambda: ocr.available()     # looked up on each call, as the adapters do
    return registry


def _arguments(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m app.engine", description="ClinicSafeAI local engine")
    parser.add_argument("command", nargs="?", choices=["serve", "setup", "clinic"], default="serve",
                        help="setup: create the encrypted vault from the terminal; serve (default): start the engine; "
                             "clinic: serve everyone on the clinic's network (docs/install/SERVER.md)")
    parser.add_argument("--port", type=int, default=8443, help="with clinic: the port it is found on")
    parser.add_argument("--rules-only", action="store_true", help="with clinic, development only: without the models")
    parser.add_argument("--ui", action="store_true", help="also serve the review screen to this computer's browser")
    parser.add_argument("--no-browser", action="store_true", help="with --ui: print the address, do not open it")
    return parser.parse_args(argv)


def run(argv=None) -> None:
    """Desktop entry point: `python -m app.engine [setup] [--ui]`. Checks the disk (R1.6) and the
    models, then serves with the vault locked; the review screen sets it up or unlocks it (/v1/vault,
    contract 0.2.0). The one-click launcher (app/launcher) starts the same engine through
    app.engine.desktop."""
    from .desktop import StartError, build, open_vault

    args = _arguments(argv)
    if args.command == "clinic":
        from .clinic.start import run as run_clinic

        raise SystemExit(run_clinic(args.port, args.rules_only))
    try:
        if args.command == "setup":
            access, _encrypted = open_vault()
            launch.setup(access)
            return
        desk = build(ui=args.ui)
    except StartError as exc:
        print(exc.message, file=sys.stderr)
        raise SystemExit(exc.code) from None
    try:
        serve(desk.app, desk.token, ui=args.ui, open_browser=args.ui and not args.no_browser)
    finally:
        desk.access.lock()
