"""Holds an answer of the engine service against contracts/api/openapi.yaml (F-43)."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

import yaml
from jsonschema import Draft202012Validator, FormatChecker

_ROOT = Path(__file__).resolve().parents[2] / "contracts"
# Refusals every route can give, said once at the head of the document instead of on each operation.
ANY_ROUTE = {400, 401, 404, 405, 413, 422, 500, 507}


@cache
def document() -> dict:
    return yaml.safe_load((_ROOT / "api" / "openapi.yaml").read_text(encoding="utf-8"))


def operation(method: str, path: str) -> dict | None:
    """The operation a call is, or None for a path that is not one of the API's."""
    found = [(template, item) for template, item in document()["paths"].items()
             if re.fullmatch(re.sub(r"\\\{[^/]+?\\\}", "[^/]+", re.escape("/v1" + template)), path)]
    found.sort(key=lambda entry: entry[0].count("{"))                  # /restore/file before /{anything}
    return found[0][1].get(method.lower()) if found else None


def _check(schema: dict, value, where: str) -> None:
    if schema.get("$ref", "").endswith(".json"):
        schema = json.loads((_ROOT / "schemas" / Path(schema["$ref"]).name).read_text(encoding="utf-8"))
    else:
        schema = {**schema, "components": document()["components"]}
    errors = [f"{'/'.join(map(str, e.absolute_path))}: {e.validator}"
              for e in Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(value)]
    assert not errors, f"{where} does not match the contract: {errors[:5]}"


def check(response) -> None:
    """Fails when the status, the type of the body or the JSON of an answer is not what the contract says."""
    request = response.request
    path, status = request.url.path, response.status_code
    spec = operation(request.method, path)
    if spec is None:
        return
    where = f"{request.method} {path} {status}"
    response.read()
    declared = spec["responses"].get(str(status))
    if declared is None:
        assert status in ANY_ROUTE, f"{where} is not in the contract"
        declared = {"$ref": "#/components/responses/Problem"}
    if "$ref" in declared:
        declared = document()["components"]["responses"][declared["$ref"].rsplit("/", 1)[1]]
    content = declared.get("content")
    if not content:
        assert not response.content, f"{where} has a body the contract does not know"
        return
    kind = response.headers.get("content-type", "").split(";")[0]
    assert kind in content, f"{where} answers {kind or 'nothing'}, not {sorted(content)}"
    if kind == "application/json" and "content-disposition" not in response.headers:
        _check(content[kind].get("schema", {}), response.json(), where)
