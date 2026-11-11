"""Local engine API: the routes of contracts/api/openapi.yaml under /v1 (spec section 10).

Desktop mode only for now: the server binds to 127.0.0.1 on a random free port and every request
needs the per-launch bearer token (R1.2, CLAUDE.md invariant 10). Server mode (TLS, sign-in, MFA)
is added in M5 and is refused until then.

Rules kept in this file:
- one audit event per call, allow-listed fields only (SEC-3);
- request and response bodies are never logged, and invalid input is never echoed back;
- uploads stay in memory, never in a temporary file (invariant 4);
- every response is marked `Cache-Control: no-store`;
- no route exists outside the contract (no documentation or schema pages).
"""

from __future__ import annotations

import json
import sys
import threading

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
from starlette.routing import Route

from contracts import CONTRACT_VERSION
from deid import audit

from .auth import authorized, new_token
from .registry import Registry
from .service import MEDIA_TYPES, EngineService, Problem

HOST = "127.0.0.1"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
MAX_UPLOAD_BYTES = 50 * 1024 * 1024          # provisional until the spec sets a limit
_FORM_OVERHEAD = 64 * 1024                    # multipart boundaries and part headers
_EVENTS = {"health": "health", "create_job": "deidentify", "get_job": "job_status", "delete_job": "job_deleted",
           "get_view": "view", "resolve_finding": "decision", "add_finding": "finding_added",
           "approve": "approve", "export": "download", "report": "report", "restore": "restore"}
_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def _problem_response(problem: Problem, request: Request) -> JSONResponse:
    request.state.audit["reason"] = problem.code
    headers = {"WWW-Authenticate": "Bearer"} if problem.status == 401 else None
    return JSONResponse(problem.body(), status_code=problem.status, headers=headers)


class _Gatekeeper(BaseHTTPMiddleware):
    """Host check, bearer token, error handling and the audit event for every call."""

    async def dispatch(self, request: Request, call_next):
        service: EngineService = request.app.state.service
        request.state.audit = {}
        try:
            if request.url.hostname not in ALLOWED_HOSTS:
                response = _problem_response(Problem("bad_host"), request)
            elif not authorized(request.headers.get("authorization"), service.token):
                response = _problem_response(Problem("unauthorized"), request)
            else:
                response = await call_next(request)
        except Exception as exc:                 # never let an error message reach a log or a response
            request.state.audit["error_type"] = type(exc).__name__
            response = _problem_response(Problem("internal_error"), request)
        response.headers.update(_HEADERS)

        fields = request.state.audit
        endpoint = request.scope.get("endpoint")
        event = _EVENTS.get(getattr(endpoint, "__name__", ""), "api_error")
        if response.status_code == 401:
            event = "access_denied"
        status = response.status_code
        outcome = "ok" if status < 400 else "denied" if status in (401, 403) else "error" if status >= 500 else "refused"
        audit.event(event, outcome=outcome, user_id="local", request_id=audit.new_id(), **fields)
        return response


# -- request parsing ---------------------------------------------------------------------------
_MISSING = object()


async def _json(request: Request, **spec) -> dict:
    """Read a JSON object and check each field: `name=(type or tuple of allowed values, default)`.
    A default of _MISSING makes the field required. Nothing from the body is quoted on failure."""
    try:
        body = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        raise Problem("invalid_request") from None
    if not isinstance(body, dict):
        raise Problem("invalid_request")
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


async def _upload(request: Request, limit: int) -> tuple[str | None, bytes]:
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        raise Problem("invalid_request") from None
    if declared > limit + _FORM_OVERHEAD:
        raise Problem("file_too_large")
    try:
        form = await request.form(max_files=1, max_fields=1)
    except Exception:
        raise Problem("invalid_request") from None
    upload = form.get("file")
    if not isinstance(upload, UploadFile):
        raise Problem("invalid_request")
    data = await upload.read()
    if len(data) > limit:
        raise Problem("file_too_large")
    return upload.filename, data


def _call(request: Request, method, *args):
    return run_in_threadpool(method, *args, request.state.audit)


# -- routes ------------------------------------------------------------------------------------
async def health(request: Request) -> Response:
    return JSONResponse(await _call(request, request.app.state.service.health))


async def create_job(request: Request) -> Response:
    name, data = await _upload(request, request.app.state.max_upload_bytes)
    job = await _call(request, request.app.state.service.create_job, name, data)
    return JSONResponse(job, status_code=201)


async def get_job(request: Request) -> Response:
    return JSONResponse(await _call(request, request.app.state.service.get_job, request.path_params["job_id"]))


async def delete_job(request: Request) -> Response:
    await _call(request, request.app.state.service.delete_job, request.path_params["job_id"])
    return Response(status_code=204)


async def get_view(request: Request) -> Response:
    return JSONResponse(await _call(request, request.app.state.service.view, request.path_params["job_id"]))


async def resolve_finding(request: Request) -> Response:
    body = await _json(request, action=(("remove", "keep"), _MISSING))
    params = request.path_params
    return JSONResponse(await _call(request, request.app.state.service.resolve_finding, params["job_id"],
                                    params["finding_id"], body["action"]))


async def add_finding(request: Request) -> Response:
    body = await _json(request, unit_id=(str, _MISSING), start=(int, _MISSING), end=(int, _MISSING),
                       category=(str, _MISSING))
    return JSONResponse(await _call(request, request.app.state.service.add_finding, request.path_params["job_id"],
                                    body["unit_id"], body["start"], body["end"], body["category"]))


async def approve(request: Request) -> Response:
    body = await _json(request, attestation=(bool, _MISSING))
    return JSONResponse(await _call(request, request.app.state.service.approve, request.path_params["job_id"],
                                    body["attestation"]))


async def export(request: Request) -> Response:
    body = await _json(request, format=(tuple(MEDIA_TYPES), _MISSING), header=(bool, False))
    data, name, media_type = await _call(request, request.app.state.service.export,
                                         request.path_params["job_id"], body["format"], body["header"])
    return Response(data, media_type=f"{media_type}; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


async def report(request: Request) -> Response:
    variant = request.query_params.get("variant", "summary")
    if variant not in ("summary", "detailed"):
        raise Problem("invalid_request")
    return JSONResponse(await _call(request, request.app.state.service.report, request.path_params["job_id"], variant))


async def restore(request: Request) -> Response:
    body = await _json(request, text=(str, _MISSING), pin=(str, None))
    return JSONResponse(await _call(request, request.app.state.service.restore, body["text"], body["pin"]))


def _on_problem(request: Request, exc: Problem) -> Response:
    return _problem_response(exc, request)


def _on_http_error(request: Request, exc: HTTPException) -> Response:
    return _problem_response(Problem("method_not_allowed" if exc.status_code == 405 else "not_found"), request)


def create_app(*, engine, vault, registry: Registry, token: str, pin_check=None, models_verified=lambda: False,
               max_upload_bytes: int = MAX_UPLOAD_BYTES, engine_version: str | None = None) -> Starlette:
    """Build the API around a PrivacyEngine, a TokenVault and the registered format adapters."""
    if engine_version is None:
        from deid import __version__ as engine_version
    # Keep uploads in memory: Starlette moves larger parts to a temporary file on disk (invariant 4).
    MultiPartParser.spool_max_size = max(MultiPartParser.spool_max_size, max_upload_bytes + _FORM_OVERHEAD)
    job = "/v1/jobs/{job_id}"
    routes = [
        Route("/v1/health", health, methods=["GET"]),
        Route("/v1/jobs", create_job, methods=["POST"]),
        Route(job, get_job, methods=["GET"]),
        Route(job, delete_job, methods=["DELETE"]),
        Route(f"{job}/view", get_view, methods=["GET"]),
        Route(f"{job}/findings/{{finding_id}}", resolve_finding, methods=["POST"]),
        Route(f"{job}/findings", add_finding, methods=["POST"]),
        Route(f"{job}/approve", approve, methods=["POST"]),
        Route(f"{job}/export", export, methods=["POST"]),
        Route(f"{job}/report", report, methods=["GET"]),
        Route("/v1/restore", restore, methods=["POST"]),
    ]
    app = Starlette(routes=routes, middleware=[Middleware(_Gatekeeper)],
                    exception_handlers={Problem: _on_problem, HTTPException: _on_http_error})
    app.state.service = EngineService(engine, vault, registry, token, pin_check, models_verified, engine_version)
    app.state.max_upload_bytes = max_upload_bytes
    return app


# -- desktop start-up --------------------------------------------------------------------------
class _Server(uvicorn.Server):
    """Prints one handshake line once the loopback port is bound, for the desktop shell (spec 4.2)."""

    def __init__(self, config: uvicorn.Config, token: str, out):
        super().__init__(config)
        self._token, self._out = token, out
        self.ready = threading.Event()

    async def startup(self, sockets=None) -> None:
        await super().startup(sockets=sockets)
        port = self.servers[0].sockets[0].getsockname()[1]
        hello = {"clinicsafeai_engine": {"host": HOST, "port": port, "token": self._token,
                                         "contract_version": CONTRACT_VERSION}}
        print(json.dumps(hello), file=self._out, flush=True)
        self.ready.set()


def serve(app: Starlette, token: str, out=None, start: bool = True) -> _Server:
    """Run the API on 127.0.0.1 with a random free port. Access logging is off: request lines are
    covered by audit events, and nothing else about a request may be written anywhere."""
    config = uvicorn.Config(app, host=HOST, port=0, access_log=False, log_level="error",
                            server_header=False, date_header=False)
    server = _Server(config, token, out if out is not None else sys.stdout)
    if start:
        server.run()
    return server


def default_registry() -> Registry:
    """The format adapters and the export writer from documents/ (milestone M2)."""
    from documents import CsvAdapter, DocumentWriter, DocxAdapter, PdfAdapter, TxtAdapter

    registry = Registry()
    for adapter in (TxtAdapter(), CsvAdapter(), DocxAdapter(), PdfAdapter()):
        registry.register(adapter)
    registry.writer = DocumentWriter()
    return registry


def run() -> None:
    """Desktop entry point: `python -m app.engine`. Loads and verifies the models, then serves."""
    from deid import models
    from deid.engine import ClinicPrivacyEngine

    try:
        engine = ClinicPrivacyEngine()           # refuses to start if a model cannot be verified
    except models.ModelIntegrityError as exc:    # names model files only, never document content
        print(f"Engine not started: {exc}", file=sys.stderr)
        raise SystemExit(3) from None
    token = new_token()
    app = create_app(engine=engine, vault=engine.vault, registry=default_registry(), token=token,
                     models_verified=models.all_verified)
    serve(app, token)
