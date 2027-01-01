"""The routes of the clinic's server (R1.3, SEC-3, SEC-8, SEC-9, D-62; contracts/api/openapi.yaml).

Files, review, downloads and Restore names are the routes of the desktop app, each on the files of whoever is
signed in. Added here: sign-in, the shared files, people, the activity log. Rules kept in this file:

- a route exists only with a line in NEEDS that says who may call it; a missing line stops the start;
- a change needs the session's own check value in a header, so another website cannot make one;
- one audit event per call, with the account's random id, and nothing typed ever in it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import functools
from pathlib import Path

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from contracts import ACCOUNT_ID, CONTRACT_VERSION, SHARED_ID
from deid import audit
from deid.vault.clinic import UNTIL_REMOVED, Account

from .. import main as local
from ..problems import Problem, unexpected
from . import this_computer
from .accounts import authenticator_address, proof
from .network import AUTHORITY_PATH
from .server import ClinicServer
from .sessions import COOKIE

CHECK_HEADER = "x-clinicsafeai-check"
UPKEEP_SECONDS = 15 * 60
_json = local._json
_ANY = object

# Who may call each route: nobody signed in yet ("open"), anyone signed in ("signed_in"), or a person with one of the roles.
NEEDS: dict[str, str | tuple[str, ...]] = {
    "get_session": "open", "sign_in": "open", "start_begin": "open", "start_finish": "open", "clinic_setup": "open",
    "clinic_recover": "open", "authority": "open",
    "sign_out": "signed_in", "change_password": "signed_in", "health": "signed_in", "get_preferences": "signed_in",
    "put_preferences": "signed_in", "get_history": ("check",), "clear_history": ("check",), "history_audit": ("check",),
    **dict.fromkeys(("create_job", "get_job", "delete_job", "get_view", "resolve_finding", "add_finding", "add_edit", "get_risk",
                     "coarsen", "get_word_lists", "put_word_lists", "get_page", "add_area", "remove_area", "approve",
                     "withdraw_approval", "export", "report", "report_pdf"), ("check",)),
    "restore": ("restore",), "restore_file": ("restore",),
    "shared_files": ("check", "restore"), "shared_file": ("check", "restore"), "shared_names": ("restore",),
    "shared_original": ("restore",),
    "unshare": ("check", "restore", "manage"),
    "take_names": ("restore",),
    **dict.fromkeys(("clinic_status", "clinic_retention", "clinic_recovery", "clinic_delete_patient", "activity", "accounts",
                     "add_account", "change_account", "reset_account", "remove_account"), ("manage",)),
}
_EVENTS = {**local._EVENTS, "get_session": "session", "sign_in": "sign_in", "sign_out": "sign_out", "start_begin": "first_sign_in",
           "start_finish": "first_sign_in", "change_password": "password_changed", "clinic_setup": "clinic_setup",
           "clinic_recover": "clinic_recover", "authority": "session", "shared_files": "shared_files",
           "shared_file": "shared_download", "shared_names": "shared_restore", "shared_original": "shared_original",
           "unshare": "shared_removed", "take_names": "names_brought",
           "clinic_status": "clinic_status", "clinic_retention": "vault_retention", "clinic_recovery": "recovery_changed",
           "clinic_delete_patient": "patient_deleted", "activity": "activity", "accounts": "accounts",
           "add_account": "account_added", "change_account": "account_changed", "reset_account": "account_reset",
           "remove_account": "account_removed"}
# What shows real names or originals: not answered when the activity log cannot say who had them.
_NOT_WITHOUT_THE_LOG = frozenset(("restore", "restore_file", "shared_files", "shared_names", "shared_original",
                                  "get_word_lists", "put_word_lists"))


def person(account: Account) -> dict:
    """An account as the screens show it."""
    return {"account_id": account.account_id, "login": account.login, "name": account.name, "roles": list(account.roles),
            "active": account.active, "waiting": account.totp_secret is None, "last_sign_in": account.last_sign_in,
            "created_at": account.created_at}


def _holds(account: Account | None, session) -> bool:
    """Whether a sign-in still stands: the account may sign in, with the password and authenticator it was opened with."""
    return account is not None and account.active and session.proof != "" and session.proof == proof(account)


def _settled(server: ClinicServer, session) -> Account | None:
    """Looked at again when no password is being changed: this may be another call of the very screen that changes it."""
    with server.accounts.one_at_a_time:
        account = server.accounts.get(session.account_id)
        return account if _holds(account, session) else None


def _server(request: Request) -> ClinicServer:
    return request.app.state.server


# -- who is calling ------------------------------------------------------------------------------------
def guarded(endpoint):
    """`endpoint`, for the people NEEDS names. Raises KeyError for a route without a line there."""
    need = NEEDS[endpoint.__name__]

    @functools.wraps(endpoint)
    async def call(request: Request) -> Response:
        changes = request.method not in ("GET", "HEAD")
        if need == "open":
            if changes and CHECK_HEADER not in request.headers:          # no page of another site can send it
                raise Problem("unauthorized")
            return await endpoint(request)
        session = request.state.session
        if session is None:
            raise Problem("signed_out")
        if changes and request.headers.get(CHECK_HEADER) != session.check:
            raise Problem("unauthorized")
        account = await run_in_threadpool(_server(request).accounts.get, session.account_id)
        if not _holds(account, session):
            account = await run_in_threadpool(_settled, _server(request), session)
        if account is None:
            raise Problem("signed_out")
        if need != "signed_in" and not set(need) & set(account.roles):
            raise Problem("not_allowed")
        session.service.sees_names = "restore" in account.roles
        request.state.service, request.state.account = session.service, account
        return await endpoint(request)

    return call


class _Door(BaseHTTPMiddleware):
    """Finds the session, turns every failure into a plain answer and writes the audit event of the call."""

    async def dispatch(self, request: Request, call_next) -> Response:
        server = _server(request)
        request.state.audit, request.state.session = {}, None
        path = request.scope["path"]
        known = (local.host_named(request) or "").lower() in server.identity.hosts       # never the server's own (F-32)
        if known and request.method in ("GET", "HEAD") and not path.startswith("/v1") and path != AUTHORITY_PATH:
            response = await call_next(request)                 # the screen's own files: no patient data
            response.headers.update(local._HEADERS)
            return response
        try:
            if not known:
                response = local._problem_response(Problem("bad_host"), request)
            else:
                request.state.session = server.sessions.get(request.cookies.get(COOKIE))
                response = await call_next(request)
        except Exception as exc:                                # no message of an error reaches a log or an answer
            request.state.audit["error_type"] = type(exc).__name__
            response = local._problem_response(unexpected(exc), request)
        response.headers.update(local._HEADERS)
        self._record(request, response.status_code)
        if audit.lost() and getattr(request.scope.get("endpoint"), "__name__", "") in _NOT_WITHOUT_THE_LOG and response.status_code < 400:
            response = local._problem_response(Problem("disk_full"), request)      # names go to nobody unrecorded (SEC-3)
            response.headers.update(local._HEADERS)
        return response

    @staticmethod
    def _record(request: Request, status: int) -> None:
        session, fields = request.state.session, request.state.audit
        event = _EVENTS.get(getattr(request.scope.get("endpoint"), "__name__", ""), "api_error")
        outcome = "ok" if status < 400 else "denied" if status in (401, 403, 423) else "error" if status >= 500 else "refused"
        for name, shape in (("account", ACCOUNT_ID), ("shared_id", SHARED_ID)):       # an id in an address can be anything
            if name in fields and not shape.fullmatch(fields[name]):
                del fields[name]
        who = fields.pop("who", None) or (session.account_id if session is not None else "unknown")
        # Anyone on the network can be turned away: those are counted, so that they cannot fill the log (F-31).
        nobody = session is None and fields.get("reason") in audit.NOT_LET_IN
        write = request.app.state.refusals.event if nobody else audit.event
        write(event, outcome=outcome, user_id=who, request_id=audit.new_id(), **fields)


def _cookie(response: Response, value: str) -> None:
    response.set_cookie(COOKIE, value, secure=True, httponly=True, samesite="strict", path="/")


def _signed_in(request: Request, account: Account, **more) -> Response:
    """Opens a session for an account that has just proved itself."""
    server = _server(request)
    server.sessions.close(request.cookies.get(COOKIE))           # the same browser: the sign-in before this one is over
    cookie, session = server.sessions.open(account.account_id, proof(account))
    request.state.audit["who"] = account.account_id
    response = JSONResponse({**_session_json(server, account, session.check), **more})
    _cookie(response, cookie)
    return response


def _session_json(server: ClinicServer, account: Account | None, check: str | None) -> dict:
    state = "signed_in" if account is not None else "signed_out" if server.is_set_up else "not_set_up"
    out = {"mode": "clinic", "state": state, "clinic": server.name, "engine_version": server.engine_version,
           "contract_version": CONTRACT_VERSION}
    if account is not None:
        out.update(user=person(account), check=check, port=server.port,
                   addresses=[h for h in server.hosts if h not in ("localhost", "127.0.0.1")])
    return out


async def _run(function, *args):
    return await run_in_threadpool(function, *args)


# -- sign-in ----------------------------------------------------------------------------------------------
async def get_session(request: Request) -> Response:
    server, session = _server(request), request.state.session
    account = await _run(server.accounts.get, session.account_id) if session is not None else None
    if session is not None and not _holds(account, session):
        account = await _run(_settled, server, session)
    return JSONResponse(await _run(_session_json, server, account, session.check if account is not None else None))


async def sign_in(request: Request) -> Response:
    body = await _json(request, login=(str, local._MISSING), password=(str, local._MISSING), code=(str, local._MISSING))
    server = _server(request)
    await _note_account(request, body["login"])
    account = await _run(server.accounts.sign_in, body["login"], body["password"], body["code"])
    return await _run(functools.partial(_signed_in, request, account))


async def _note_account(request: Request, login: str) -> None:
    """The account a refused sign-in was tried on goes into the log; what was typed never does."""
    account = await _run(_server(request).vault.account_by_login, " ".join(login.split()).lower()[:40])
    if account is not None:
        request.state.audit["account"] = account.account_id


async def sign_out(request: Request) -> Response:
    await _run(_server(request).sessions.close, request.cookies.get(COOKIE))
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return response


def _enrolment_json(server: ClinicServer, login: str, enrolment: str, secret: str) -> dict:
    address = authenticator_address(server.name, " ".join(login.split()).lower(), secret)
    return {"enrolment": enrolment, "secret": secret, "picture": _qr(address)}


def _qr(text: str) -> str:
    """A QR code as a picture the screen can show."""
    import cv2

    code = cv2.copyMakeBorder(cv2.QRCodeEncoder.create().encode(text), 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255)
    size = max(1, 240 // code.shape[0]) * code.shape[0]
    done, png = cv2.imencode(".png", cv2.resize(code, (size, size), interpolation=cv2.INTER_NEAREST))
    return "data:image/png;base64," + base64.b64encode(png.tobytes()).decode("ascii") if done else ""


async def start_begin(request: Request) -> Response:
    body = await _json(request, login=(str, local._MISSING), start_code=(str, local._MISSING), password=(str, local._MISSING))
    server = _server(request)
    await _note_account(request, body["login"])
    enrolment, secret = await _run(server.accounts.begin, body["login"], body["start_code"], body["password"])
    return JSONResponse(await _run(_enrolment_json, server, body["login"], enrolment, secret))


async def start_finish(request: Request) -> Response:
    body = await _json(request, enrolment=(str, local._MISSING), code=(str, local._MISSING))
    account, passphrase = await _run(_server(request).finish, body["enrolment"], body["code"])
    more = {"recovery_passphrase": passphrase} if passphrase else {}
    return await _run(functools.partial(_signed_in, request, account, **more))


async def clinic_setup(request: Request) -> Response:
    body = await _json(request, setup_code=(str, local._MISSING), clinic=(str, local._MISSING), name=(str, local._MISSING),
                       login=(str, local._MISSING), password=(str, local._MISSING), retention_days=(_ANY, UNTIL_REMOVED))
    server = _server(request)
    enrolment, secret = await _run(server.set_up, body["setup_code"], body["clinic"], body["name"], body["login"],
                                   body["password"], body["retention_days"])
    return JSONResponse(await _run(_enrolment_json, server, body["login"], enrolment, secret), status_code=201)


async def clinic_recover(request: Request) -> Response:
    body = await _json(request, recovery_passphrase=(str, local._MISSING), login=(str, local._MISSING))
    await _note_account(request, body["login"])
    code = await _run(_server(request).recover, body["recovery_passphrase"], body["login"])
    return JSONResponse({"start_code": code})


async def change_password(request: Request) -> Response:
    body = await _json(request, current=(str, local._MISSING), new=(str, local._MISSING))
    server, session = _server(request), request.state.session

    def change() -> None:
        with server.accounts.one_at_a_time:
            session.proof = proof(server.accounts.change_password(session.account_id, body["current"], body["new"]))

    await _run(change)
    await _run(server.sessions.close_account, session.account_id, session)
    return Response(status_code=204)


async def authority(request: Request) -> Response:
    """The server's authority: a public certificate, which a computer checks against the check code."""
    return Response(_server(request).identity.authority, media_type="application/x-pem-file")


# -- shared files -------------------------------------------------------------------------------------------
async def shared_files(request: Request) -> Response:
    """The search is in the body: it can be a patient's name, and an address is kept in more places than a body."""
    body, account = await _json(request, query=(str, "")), request.state.account
    query = body["query"]
    if len(query) > 80:
        raise Problem("invalid_request")
    names = "restore" in account.roles
    files, total = await _run(request.state.service.shared_list, query, names, request.state.audit)
    people = await _run(_server(request).people)
    return JSONResponse({"names": names, "total": total, "items": [
        {**f.json(), "made_by": people.get(f.made_by), "mine": f.made_by == account.account_id} for f in files]})


def _as_download(answer: tuple[bytes, str, str, int, int]) -> Response:
    data, name, media_type, restored, unknown = answer
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{name}"', "X-Restored-Count": str(restored),
        "X-Unknown-Count": str(unknown)})


async def shared_file(request: Request) -> Response:
    return _as_download(await _run(request.state.service.shared_file, request.path_params["file_id"], False, request.state.audit))


async def shared_names(request: Request) -> Response:
    """The file with the real names in it. A POST, so that no address of it can be kept or opened again."""
    return _as_download(await _run(request.state.service.shared_file, request.path_params["file_id"], True, request.state.audit))


async def shared_original(request: Request) -> Response:
    data, name, media_type = await _run(request.state.service.shared_original, request.path_params["file_id"], request.state.audit)
    return Response(data, media_type=media_type, headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def unshare(request: Request) -> Response:
    await _run(request.state.service.unshare, request.path_params["file_id"], "manage" in request.state.account.roles,
               request.state.audit)
    return Response(status_code=204)


# -- the server and its people ----------------------------------------------------------------------------------
async def _status(request: Request) -> Response:
    server = _server(request)
    return JSONResponse({**await _run(server.status), "public_network": await _run(this_computer.on_a_public_network, server.number())})


async def clinic_status(request: Request) -> Response:
    return await _status(request)


async def clinic_retention(request: Request) -> Response:
    body = await _json(request, retention_days=(_ANY, local._MISSING))
    await _run(_server(request).set_retention, body["retention_days"])
    return await _status(request)


async def clinic_recovery(request: Request) -> Response:
    """A new recovery passphrase, for one that was lost while the server still opens."""
    body, server = await _json(request, password=(str, local._MISSING)), _server(request)
    await _run(server.accounts.confirm_password, request.state.account.account_id, body["password"])
    return JSONResponse({"recovery_passphrase": await _run(server.new_recovery)})


async def take_names(request: Request) -> Response:
    """Names an app saved on its own computer before it was joined here (D-65)."""
    body, server = await _json(request, codes=(list, local._MISSING)), _server(request)
    counts = await _run(server.vault.take_codes, body["codes"], request.state.account.account_id)
    request.state.audit["entities_found"] = counts["added"]
    return JSONResponse(counts)


async def clinic_delete_patient(request: Request) -> Response:
    body, server = await _json(request, token=(str, local._MISSING), password=(str, local._MISSING)), _server(request)
    await _run(server.accounts.confirm_password, request.state.account.account_id, body["password"])
    counts = await _run(server.delete_patient, body["token"])
    request.state.audit["documents"] = counts.get("documents", 0)
    return JSONResponse(counts)


async def activity(request: Request) -> Response:
    account_id, server = request.query_params.get("account") or None, _server(request)
    items = await _run(server.activity, account_id)
    people, here = await _run(server.people), {a.account_id for a in await _run(server.accounts.all)}
    return JSONResponse({
        "people": [{"account_id": k, "name": name, "removed": k not in here} for k, name in people.items()],
        "items": [{**i, "name": people.get(i.get("user_id")), "about": people.get(i.get("account"))} for i in items]})


async def accounts(request: Request) -> Response:
    return JSONResponse({"items": [person(a) for a in await _run(_server(request).accounts.all)]})


async def add_account(request: Request) -> Response:
    body = await _json(request, login=(str, local._MISSING), name=(str, local._MISSING), roles=(list, local._MISSING))
    account, code = await _run(_server(request).accounts.add, body["login"], body["name"], body["roles"])
    request.state.audit["account"] = account.account_id
    return JSONResponse({"account": person(account), "start_code": code}, status_code=201)


async def _sign_out_everywhere(request: Request, account_id: str) -> None:
    """What was taken away from a person is gone at once, with the files that were open."""
    mine = request.state.session if account_id == request.state.account.account_id else None
    await _run(_server(request).sessions.close_account, account_id, mine)


async def change_account(request: Request) -> Response:
    body, people = await _json(request, roles=(list, None), active=(bool, None)), _server(request).accounts
    account_id = request.state.audit["account"] = request.path_params["account_id"]
    before = await _run(people.get, account_id)
    after = await _run(people.change, account_id, body["roles"], body["active"])
    if not after.active or before is None or set(before.roles) - set(after.roles):       # something more to do ends nothing
        await _sign_out_everywhere(request, account_id)
    return JSONResponse(person(after))


def _about(request: Request) -> str:
    """The account a call is about, noted for the log."""
    request.state.audit["account"] = request.path_params["account_id"]
    return request.path_params["account_id"]


async def reset_account(request: Request) -> Response:
    if request.path_params["account_id"] == request.state.account.account_id:
        raise Problem("own_account")                              # one's own sign-in is not reset by a slip
    account, code = await _run(_server(request).accounts.reset, _about(request))
    await _sign_out_everywhere(request, account.account_id)
    return JSONResponse({"account": person(account), "start_code": code})


async def remove_account(request: Request) -> Response:
    if request.path_params["account_id"] == request.state.account.account_id:
        raise Problem("own_account")
    account = await _run(_server(request).accounts.remove, _about(request))
    await _sign_out_everywhere(request, account.account_id)
    return Response(status_code=204)


# -- the app ---------------------------------------------------------------------------------------------------------
def _routes() -> list[Route]:
    shared, one = "/v1/shared/{file_id}", "/v1/accounts/{account_id}"
    own = [
        Route(AUTHORITY_PATH, authority, methods=["GET"]),
        Route("/v1/session", get_session, methods=["GET"]),
        Route("/v1/session", sign_in, methods=["POST"]),
        Route("/v1/session", sign_out, methods=["DELETE"]),
        Route("/v1/session/start", start_begin, methods=["POST"]),
        Route("/v1/session/start/finish", start_finish, methods=["POST"]),
        Route("/v1/session/password", change_password, methods=["PUT"]),
        Route("/v1/shared/search", shared_files, methods=["POST"]),
        Route(shared, shared_file, methods=["GET"]),
        Route(shared, unshare, methods=["DELETE"]),
        Route(f"{shared}/names", shared_names, methods=["POST"]),
        Route(f"{shared}/original", shared_original, methods=["POST"]),
        Route("/v1/clinic", clinic_status, methods=["GET"]),
        Route("/v1/clinic/setup", clinic_setup, methods=["POST"]),
        Route("/v1/clinic/recover", clinic_recover, methods=["POST"]),
        Route("/v1/clinic/recovery", clinic_recovery, methods=["POST"]),
        Route("/v1/clinic/retention", clinic_retention, methods=["PUT"]),
        Route("/v1/clinic/patients/delete", clinic_delete_patient, methods=["POST"]),
        Route("/v1/clinic/names", take_names, methods=["POST"]),
        Route("/v1/clinic/activity", activity, methods=["GET"]),
        Route("/v1/accounts", accounts, methods=["GET"]),
        Route("/v1/accounts", add_account, methods=["POST"]),
        Route(one, change_account, methods=["PUT"]),
        Route(one, remove_account, methods=["DELETE"]),
        Route(f"{one}/reset", reset_account, methods=["POST"]),
    ]
    return [Route(r.path, guarded(r.endpoint), methods=sorted(r.methods - {"HEAD"})) for r in [*own, *local.work_routes()]]


async def _look_after(server: ClinicServer, refusals: audit.Refusals | None = None) -> None:
    """Ends sign-ins nobody uses (SEC-7) and does the day's upkeep."""
    async def attempt(work, *args):
        try:
            return await run_in_threadpool(work, *args)
        except Exception as exc:                                    # a full disk must not end the watch
            audit.event("clinic_upkeep", outcome="error", user_id="server", request_id=audit.new_id(), error_type=type(exc).__name__)

    waited = UPKEEP_SECONDS
    while True:
        if refusals is not None:
            refusals.settle()
        for account_id in await attempt(server.sessions.close_idle) or ():
            audit.event("sign_out", outcome="ok", reason="idle", user_id=account_id, request_id=audit.new_id())
        if waited >= UPKEEP_SECONDS:
            waited = 0
            await attempt(server.keep_up)
        else:
            await attempt(server.look_at_hosts, True)
        await asyncio.sleep(local.IDLE_CHECK_SECONDS)
        waited += local.IDLE_CHECK_SECONDS


@contextlib.asynccontextmanager
async def _lifespan(app: Starlette):
    watcher = asyncio.create_task(_look_after(app.state.server, app.state.refusals))
    try:
        yield
    finally:
        watcher.cancel()
        app.state.refusals.settle(closing=True)


def create_clinic_app(server: ClinicServer, ui_dir: Path | None, max_upload_bytes: int = local.MAX_UPLOAD_BYTES) -> Starlette:
    """
    The web application of a clinic server.

    Args:
        server (ClinicServer): Its vault, engine and people.
        ui_dir (Path | None): The built screen; None serves the API alone.
        max_upload_bytes (int): The largest file taken.

    Raises:
        KeyError: A route has no line in NEEDS.
    """
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, max_upload_bytes + local._FORM_OVERHEAD)   # invariant 4
    routes: list = _routes()
    if ui_dir is not None:
        routes.append(Mount("/", app=StaticFiles(directory=ui_dir, html=True), name="ui"))
    app = Starlette(routes=routes, middleware=[Middleware(_Door)], lifespan=_lifespan,
                    exception_handlers={Problem: local._on_problem, HTTPException: local._on_http_error})
    app.state.server, app.state.max_upload_bytes = server, max_upload_bytes
    app.state.refusals = audit.Refusals(user_id="unknown")
    return app
