from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.security import CSP
from tests.interfaces.web.harness import HOST, ORIGIN, PORT, WebHarness

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.beets_env import BeetsEnv


@pytest.fixture
def client(beets_env: BeetsEnv, tmp_path: Path) -> TestClient:
    web = WebHarness(beets_env, tmp_path)
    return web.client(web.services())


@pytest.mark.parametrize(
    ("host", "status"),
    [
        ("evil.example", 400),
        ("127.0.0.1:8338", 200),
        ("localhost:8338", 200),
        (HOST, 200),
        (f"{HOST}:8338", 200),
        (f"{HOST}.evil.example", 400),
    ],
)
def test_only_a_loopback_host_or_the_web_host_is_served(
    client: TestClient, host: str, status: int
) -> None:
    assert client.get("/", headers={"host": host}).status_code == status


CHANGES = ["/api/run/stop", "/api/run/batch", "/api/run/undo"]


@pytest.mark.parametrize("path", CHANGES)
@pytest.mark.parametrize(
    ("origin", "forbidden"),
    [
        (None, True),
        ("http://evil.example", True),
        (f"http://{HOST}:{PORT + 1}", True),
        (f"https://{HOST}", True),
        (ORIGIN, False),
        (f"http://{HOST}", False),
        (f"http://{HOST}:{PORT}", False),
    ],
    ids=[
        "absent",
        "foreign",
        "host-other-port",
        "host-https",
        "own",
        "host-proxied",
        "host-direct",
    ],
)
def test_a_change_needs_the_app_s_own_origin(
    client: TestClient, path: str, origin: str | None, *, forbidden: bool
) -> None:
    headers = {"content-type": "application/json"}
    if origin is not None:
        headers["origin"] = origin
    else:
        _ = client.headers.pop("origin")
    response = client.post(path, content=b"{}", headers=headers)
    assert (response.status_code == 403) is forbidden


@pytest.mark.parametrize("path", CHANGES)
def test_a_change_needs_a_json_body(client: TestClient, path: str) -> None:
    response = client.post(path, content=b"{}", headers={"content-type": "text/plain"})
    assert response.status_code == 415


def test_a_preflight_gets_no_cors_header(client: TestClient) -> None:
    response = client.options(
        "/api/folders",
        headers={"access-control-request-method": "POST"},
    )
    assert [
        name
        for name, _ in response.headers.multi_items()
        if name.startswith("access-control-")
    ] == []


@pytest.mark.parametrize(
    ("path", "headers"),
    [("/", {}), ("/api/folders", {}), ("/", {"host": "evil.example"})],
    ids=["page", "api", "refused"],
)
def test_every_response_carries_the_content_security_policy(
    client: TestClient, path: str, headers: dict[str, str]
) -> None:
    assert client.get(path, headers=headers).headers["content-security-policy"] == CSP
