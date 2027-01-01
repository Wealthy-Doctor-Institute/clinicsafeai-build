"""F-43: what the service answers is what contracts/api/openapi.yaml says. Every answer to a client of
`make_client` is held against the document (tests/support/contract.py); here, that the document and the routes
are the same set, and the answers no other test asks for."""

import pytest

from tests.support import contract

from .conftest import upload

ONLY_ON_A_SERVER = ("/session/", "/shared/", "/clinic")


def test_f43_every_route_is_in_the_contract(client):
    served = {(method, route.path) for route in client.app.routes for method in (getattr(route, "methods", None) or ())
              if route.path.startswith("/v1") and method != "HEAD"}
    missing = [(m, p) for m, p in sorted(served) if contract.operation(m, p.replace("{", "x").replace("}", "")) is None]
    assert not missing


def test_f43_health_needs_the_token_and_the_contract_says_so():
    assert contract.document()["paths"]["/health"]["get"].get("security") != []


def test_f43_refusals_and_approving_again(client):
    jid = upload(client).json()["job_id"]
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 200
    assert client.post(f"/v1/jobs/{jid}/approve", json={"attestation": True}).status_code == 409
    assert client.post(f"/v1/jobs/{jid}/areas", json={"page": 1, "box": [1, 1, 9, 9]}).status_code == 409
    assert client.post("/v1/testlab/sample", content=b"x" * 9_000_000).status_code == 413
    client.post("/v1/testlab/runs", json={"corpus": "holdout", "notes": 5})
    assert client.get(f"/v1/jobs/{jid}/report").status_code == 200
    assert client.delete(f"/v1/jobs/{jid}").status_code == 204


def test_f43_the_check_itself_catches_a_wrong_answer(client):
    answer = client.get("/v1/health")
    answer._content = b'{"status": "fine"}'
    with pytest.raises(AssertionError):
        contract.check(answer)
