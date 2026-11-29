"""Tests for settings, identity, authorization and audit events."""

import base64
import json

import pytest

from deid import audit
from deid.security import (ConfigError, authorize, can_view_raw, load_settings,
                           principal_from_headers)

GOOD_SECRET = "a" * 16 + "b" * 16 + "c" * 8


def principal_header(oid="11111111-2222", upn="jane@clinic.org", roles=("Deid.User",), role_typ=None):
    claims = [{"typ": "http://schemas.microsoft.com/identity/claims/objectidentifier", "val": oid},
              {"typ": "preferred_username", "val": upn}]
    claims += [{"typ": "roles", "val": r} for r in roles]
    doc = {"auth_typ": "aad", "claims": claims, "name_typ": "name", "role_typ": role_typ or "roles"}
    return base64.b64encode(json.dumps(doc).encode()).decode().rstrip("=")


def prod(**over):
    env = {"DEID_ENV": "production", "DEID_SECRET": GOOD_SECRET}
    env.update(over)
    return load_settings(env)


# ---------------------------------------------------------------- settings: fail closed
def test_production_requires_secret():
    with pytest.raises(ConfigError, match="DEID_SECRET is not set"):
        load_settings({"DEID_ENV": "production"})


@pytest.mark.parametrize("secret", ["change-me-local-dev-only", "short"])
def test_production_rejects_weak_secret(secret):
    with pytest.raises(ConfigError, match="at least 32"):
        load_settings({"DEID_ENV": "production", "DEID_SECRET": secret})


def test_production_defaults_are_conservative():
    s = prod()
    assert s.production and s.allowed_engines == ("rules", "gliner2", "openmed")
    assert s.allow_raw_view is False and s.audit_fingerprints is False
    assert s.idle_timeout_min == 15


def test_rules_engine_cannot_be_disabled():
    with pytest.raises(ConfigError, match="rules"):
        prod(DEID_ALLOWED_ENGINES="gliner2")


def test_unknown_env_and_engine_rejected():
    with pytest.raises(ConfigError):
        load_settings({"DEID_ENV": "staging"})
    with pytest.raises(ConfigError, match="Unknown engines"):
        prod(DEID_ALLOWED_ENGINES="rules,gpt")


def test_error_message_never_contains_secret():
    with pytest.raises(ConfigError) as e:
        load_settings({"DEID_ENV": "production", "DEID_SECRET": "tooshortsecretvalue"})
    assert "tooshortsecretvalue" not in str(e.value)


# ---------------------------------------------------------------- identity
def test_principal_parsed_from_easy_auth_headers():
    h = {"X-MS-CLIENT-PRINCIPAL": principal_header(), "X-MS-CLIENT-PRINCIPAL-ID": "11111111-2222",
         "X-MS-CLIENT-PRINCIPAL-NAME": "jane@clinic.org"}
    p = principal_from_headers(h)
    assert p.user_id == "11111111-2222" and p.name == "jane@clinic.org" and p.roles == {"Deid.User"}


def test_headers_are_case_insensitive_and_role_typ_honored():
    uri = "http://schemas.microsoft.com/ws/2008/06/identity/claims/role"
    raw = base64.b64encode(json.dumps({"claims": [
        {"typ": "oid", "val": "abc"}, {"typ": uri, "val": "Deid.Admin"}], "role_typ": uri}).encode()).decode()
    p = principal_from_headers({"x-ms-client-principal": raw})
    assert p.user_id == "abc" and p.roles == {"Deid.Admin"}


@pytest.mark.parametrize("headers", [{}, None, {"X-MS-CLIENT-PRINCIPAL": "%%%not-base64%%%"},
                                     {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(b"{}").decode()},
                                     {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(b"[1, 2]").decode()},
                                     {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(b'"text"').decode()},
                                     {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(b'{"claims": "x"}').decode()},
                                     {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(b'{"claims": [1, null]}').decode()}])
def test_missing_or_malformed_principal_is_unauthenticated(headers):
    assert principal_from_headers(headers) is None


# ---------------------------------------------------------------- authorization
def test_production_denies_without_sign_in():
    d = authorize({}, prod())
    assert not d.allowed and d.reason == "not_authenticated"


def test_production_denies_without_role():
    d = authorize({"X-MS-CLIENT-PRINCIPAL": principal_header(roles=())}, prod())
    assert not d.allowed and d.reason == "missing_role"


def test_user_role_allowed_but_cannot_view_raw():
    s = prod(DEID_ALLOW_RAW_VIEW="true")
    d = authorize({"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Deid.User",))}, s)
    assert d.allowed and not can_view_raw(d.principal, s)


def test_admin_raw_view_requires_flag():
    admin = {"X-MS-CLIENT-PRINCIPAL": principal_header(roles=("Deid.Admin",))}
    assert not can_view_raw(authorize(admin, prod()).principal, prod())
    s = prod(DEID_ALLOW_RAW_VIEW="true")
    assert can_view_raw(authorize(admin, s).principal, s)


def test_development_mode_requires_explicit_opt_in():
    with pytest.raises(ConfigError, match="DEID_SECRET"):
        load_settings({})                       # unset DEID_ENV means production
    d = authorize({}, load_settings({"DEID_ENV": "development"}))
    assert d.allowed and d.principal.dev and d.reason == "dev_mode"


# ---------------------------------------------------------------- audit
def test_audit_rejects_fields_outside_allow_list(capsys):
    with pytest.raises(ValueError, match="not allowed"):
        audit.event("deidentify", note_text="Maria Gonzalez")
    with pytest.raises(ValueError, match="unknown audit event"):
        audit.event("export_everything")


def test_audit_event_is_one_json_line_without_phi(capsys):
    from deid import DeidConfig, Deidentifier
    res = Deidentifier(DeidConfig(engines=("rules",), secret=GOOD_SECRET)).process(
        "Patient: Maria Gonzalez  MRN: 4482913  DOB: 03/14/1961")
    audit.event("deidentify", user_id="u1", session_id="s1", **audit.from_result(res.audit, False))
    line = capsys.readouterr().out.strip().splitlines()[-1]
    rec = json.loads(line)
    assert rec["log_type"] == "deid_audit" and rec["event"] == "deidentify" and rec["entities_found"] >= 3
    for raw in ["Maria", "Gonzalez", "4482913", "03/14/1961"]:
        assert raw not in line
    assert "fingerprints" not in rec


def test_fingerprints_only_when_enabled():
    from deid import DeidConfig, Deidentifier
    res = Deidentifier(DeidConfig(engines=("rules",), secret=GOOD_SECRET)).process("MRN: 4482913")
    assert "fingerprints" in audit.from_result(res.audit, True)
    assert "fingerprints" not in audit.from_result(res.audit, False)


# ---------------------------------------------------------------- audit fields added in M1 (SEC-3)
def test_sec3_document_audit_fields_carry_no_phi(capsys):
    import hashlib

    from contracts import CanonicalDocument, ContentUnit, Locator
    from deid.engine import ClinicPrivacyEngine

    lines = ["Patient: Maria Gonzalez  MRN: 4482913", "DOB: 03/14/1961  Phone: (419) 555-0182",
             "Spoke with her daughter alicia who manages meds."]
    units = [ContentUnit(f"u{i:04d}", line, Locator("text", paragraph=i)) for i, line in enumerate(lines)]
    doc = CanonicalDocument("job-audit-1", "txt", hashlib.sha256(b"synthetic").hexdigest(), units)
    engine = ClinicPrivacyEngine(engines=("rules",), verify_engines=(),
                                 models=[{"name": "example/model", "revision": "a" * 40, "sha256": "b" * 64}])
    result = engine.process_document(doc)
    fields = audit.from_document_result(result, doc.source_type)
    assert fields["file_type"] == "txt" and fields["gate"] == "REVIEW" and fields["review_items"] == 1
    assert fields["by_entity"]["MRN"] == 1 and fields["entities_found"] == len(result.findings)
    assert fields["models"] == [{"name": "example/model", "revision": "a" * 40}]
    audit.event("deidentify", user_id="u1", **fields)
    line = capsys.readouterr().out.strip().splitlines()[-1]
    rec = json.loads(line)
    assert rec["engine_version"] == result.engine_version and rec["file_type"] == "txt"
    tokens = [f.replacement for f in result.findings]
    for raw in ["Maria", "Gonzalez", "4482913", "03/14/1961", "555-0182", "alicia", "job-audit-1", *tokens]:
        assert raw not in line


@pytest.mark.parametrize("fields", [
    {"file_type": "maria_gonzalez_note.txt"},                         # a file name is not a file type
    {"file_type": "exe"},
    {"engine_version": "Maria Gonzalez"},
    {"models": [{"name": "m", "revision": "r", "note": "Maria Gonzalez"}]},
    {"models": "Maria Gonzalez"},
    {"models": [{"name": "Maria Gonzalez 4482913", "revision": "r"}]},
])
def test_sec3_new_audit_fields_reject_free_text(fields):
    with pytest.raises(ValueError):
        audit.event("deidentify", **fields)
