"""Every route of the service, also one added later, needs the token, and says no more than that."""

import pytest
from app.engine.main import work_routes


def routes(client):
    for route in client.app.routes:
        for method in sorted(getattr(route, "methods", None) or ()):
            if route.path.startswith("/v1"):
                yield method, route.path


@pytest.mark.parametrize("authorization", [None, "Bearer wrong", "Basic abc"])
def test_r1_2_every_route_needs_the_token(make_client, authorization):
    client = make_client()
    del client.headers["Authorization"]
    headers = {} if authorization is None else {"Authorization": authorization}
    seen = list(routes(client))
    assert len(seen) >= len(work_routes())
    for method, path in seen:
        answer = client.request(method, path.replace("{", "").replace("}", ""), headers=headers)
        assert answer.status_code == 401, (method, path)
        if method != "HEAD":
            assert answer.json()["code"] == "unauthorized"
