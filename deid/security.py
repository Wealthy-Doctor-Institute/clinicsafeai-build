"""Runtime settings, caller identity and authorization.

Production model
----------------
* Azure Container Apps built-in authentication ("Easy Auth") signs users in with
  Microsoft Entra ID before any request reaches the app, and injects the caller's
  identity as request headers. Microsoft documents that external requests cannot set
  these headers; they are present only when the platform sets them.
* The Entra app registration has "Assignment required" enabled and two app roles.
  Only users or groups assigned a role can obtain a token at all; the app then checks
  the role claim again (defense in depth) before showing anything.
* Settings come from environment variables. In production the process refuses to
  start on any unsafe configuration (fail closed) rather than falling back to a default.
"""

from __future__ import annotations

import base64
import binascii
import json
import os
from dataclasses import dataclass, field

from .pipeline import ENGINES

# Role claim types seen in Easy Auth principals (App Service / Container Apps map the
# token's "roles" claim; some configurations surface the WS-Fed role URI instead).
_ROLE_CLAIM_TYPES = {"roles", "role", "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"}
_OID_CLAIM_TYPES = {"oid", "http://schemas.microsoft.com/identity/claims/objectidentifier"}
_NAME_CLAIM_TYPES = {"preferred_username", "upn", "name",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/upn",
                     "http://schemas.xmlsoap.org/ws/2005/05/identity/claims/name"}

DEV_SECRET = "change-me-local-dev-only"
MIN_SECRET_CHARS = 32


class ConfigError(RuntimeError):
    """Raised when production configuration is unsafe. The message never contains secrets."""


@dataclass(frozen=True)
class Settings:
    env: str                              # "production" | "development"
    secret: str
    allowed_engines: tuple[str, ...]
    default_engines: tuple[str, ...]
    user_role: str
    admin_role: str
    idle_timeout_min: int
    audit_fingerprints: bool
    allow_raw_view: bool
    verify_engines: tuple[str, ...] = ()

    @property
    def production(self) -> bool:
        return self.env == "production"


def _csv(value: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    if not value:
        return default
    return tuple(v.strip() for v in value.split(",") if v.strip())


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_settings(environ: dict | None = None) -> Settings:
    e = os.environ if environ is None else environ
    # Production unless development is requested explicitly: an unset variable must never open
    # the app without sign-in.
    env = (e.get("DEID_ENV") or "production").strip().lower()
    if env not in {"production", "development"}:
        raise ConfigError("DEID_ENV must be 'production' or 'development'.")
    prod = env == "production"

    secret = e.get("DEID_SECRET") or ("" if prod else DEV_SECRET)
    allowed = _csv(e.get("DEID_ALLOWED_ENGINES"), ("rules", "gliner2", "openmed") if prod else ENGINES)
    default = _csv(e.get("DEID_DEFAULT_ENGINES"), ("rules", "gliner2"))
    try:
        idle = int(e.get("DEID_IDLE_TIMEOUT_MIN") or 15)
    except ValueError as exc:
        raise ConfigError("DEID_IDLE_TIMEOUT_MIN must be an integer.") from exc

    s = Settings(
        env=env, secret=secret, allowed_engines=allowed,
        default_engines=tuple(x for x in default if x in allowed),
        user_role=e.get("DEID_USER_ROLE") or "Deid.User",
        admin_role=e.get("DEID_ADMIN_ROLE") or "Deid.Admin",
        idle_timeout_min=idle,
        audit_fingerprints=_bool(e.get("DEID_AUDIT_FINGERPRINTS"), False),
        allow_raw_view=_bool(e.get("DEID_ALLOW_RAW_VIEW"), not prod),
        verify_engines=_csv(e.get("DEID_VERIFY_ENGINES"), ()),
    )
    problems = validate(s)
    if problems:
        raise ConfigError("; ".join(problems))
    return s


def validate(s: Settings) -> list[str]:
    problems = []
    unknown = set(s.allowed_engines) - set(ENGINES)
    if unknown:
        problems.append(f"Unknown engines in DEID_ALLOWED_ENGINES: {sorted(unknown)}")
    if "rules" not in s.allowed_engines:
        problems.append("The 'rules' engine must be allowed; structured identifiers depend on it.")
    bad_verify = set(s.verify_engines) - (set(ENGINES) - {"rules"})
    if bad_verify:
        problems.append(f"Unknown or invalid engines in DEID_VERIFY_ENGINES: {sorted(bad_verify)}")
    if not s.default_engines:
        problems.append("DEID_DEFAULT_ENGINES has no engine that is also allowed.")
    if not 1 <= s.idle_timeout_min <= 60:
        problems.append("DEID_IDLE_TIMEOUT_MIN must be between 1 and 60.")
    if s.production:
        if not s.secret:
            problems.append("DEID_SECRET is not set (expected from Key Vault).")
        elif s.secret == DEV_SECRET or len(s.secret) < MIN_SECRET_CHARS:
            problems.append(f"DEID_SECRET must be a random value of at least {MIN_SECRET_CHARS} characters.")
        if s.user_role == s.admin_role:
            problems.append("DEID_USER_ROLE and DEID_ADMIN_ROLE must differ.")
    return problems


# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Principal:
    user_id: str                      # Entra object id (oid)
    name: str                         # UPN or display name; workforce identity, not patient data
    roles: frozenset[str] = field(default_factory=frozenset)
    idp: str = "aad"
    dev: bool = False

    def has(self, role: str) -> bool:
        return role in self.roles


def _get(headers, name: str) -> str | None:
    if headers is None:
        return None
    v = headers.get(name)
    if v is None and hasattr(headers, "items"):
        low = name.lower()
        for k, val in headers.items():
            if k.lower() == low:
                return val
    return v


def principal_from_headers(headers) -> Principal | None:
    """Build the caller from Easy Auth headers. Returns None when not authenticated."""
    raw = _get(headers, "X-MS-CLIENT-PRINCIPAL")
    pid = _get(headers, "X-MS-CLIENT-PRINCIPAL-ID")
    pname = _get(headers, "X-MS-CLIENT-PRINCIPAL-NAME")
    idp = _get(headers, "X-MS-CLIENT-PRINCIPAL-IDP") or "aad"
    roles: set[str] = set()
    oid = name = None
    if raw:
        try:
            pad = "=" * (-len(raw) % 4)
            doc = json.loads(base64.b64decode(raw + pad))
        except (binascii.Error, ValueError, UnicodeDecodeError):
            return None                    # malformed principal: treat as unauthenticated
        if not isinstance(doc, dict) or not isinstance(doc.get("claims", []), list):
            return None
        role_typ = doc.get("role_typ") if isinstance(doc.get("role_typ"), str) else None
        for c in doc.get("claims") or []:
            if not isinstance(c, dict):
                continue
            typ, val = c.get("typ"), c.get("val")
            if not isinstance(typ, str) or not isinstance(val, (str, int)):
                continue
            if typ in _ROLE_CLAIM_TYPES or (role_typ and typ == role_typ):
                roles.add(str(val))
            elif typ in _OID_CLAIM_TYPES and not oid:
                oid = str(val)
            elif typ in _NAME_CLAIM_TYPES and not name:
                name = str(val)
    user_id = pid or oid
    if not user_id:
        return None
    return Principal(user_id=user_id, name=pname or name or user_id, roles=frozenset(roles), idp=idp)


def dev_principal(settings: Settings) -> Principal:
    return Principal(user_id="local-dev", name="local developer",
                     roles=frozenset({settings.user_role, settings.admin_role}), idp="none", dev=True)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    principal: Principal | None


def authorize(headers, settings: Settings) -> Decision:
    """Deny by default. Development mode without headers gets a labelled local principal."""
    p = principal_from_headers(headers)
    if p is None:
        if settings.production:
            return Decision(False, "not_authenticated", None)
        return Decision(True, "dev_mode", dev_principal(settings))
    if not (p.has(settings.user_role) or p.has(settings.admin_role)):
        return Decision(False, "missing_role", p)
    return Decision(True, "ok", p)


def can_view_raw(p: Principal, settings: Settings) -> bool:
    return settings.allow_raw_view and p.has(settings.admin_role)
