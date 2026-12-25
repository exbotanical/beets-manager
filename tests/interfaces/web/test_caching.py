from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.models import PLANNING_STATES, EnqueueResult
from tests.interfaces.cli.albums import release
from tests.interfaces.web.harness import WebHarness, key, wait_for

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from beets_manager.interfaces.web.services import Services
    from tests.beets_env import BeetsEnv

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
UNKNOWN_JOB = "0" * 32


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _path(web: WebHarness, services: Services, client: TestClient, name: str) -> str:
    """Return the path of the endpoint ``name`` once a queued release is planned."""
    folder = web.downloads / "one"
    response = client.post("/api/queue", json={"folders": [key(folder)]})
    (job,) = EnqueueResult.model_validate_json(response.content).jobs
    wait_for(lambda: services.queue.job(job).state not in PLANNING_STATES)
    return {
        "folders": "/api/folders",
        "queue": "/api/queue",
        "job": f"/api/jobs/{job}",
        "cover": f"/api/releases/{key(folder)}/cover",
    }[name]


@pytest.mark.parametrize("name", ["folders", "queue", "job", "cover"])
def test_a_response_is_tagged_and_a_request_naming_its_tag_gets_no_body(
    web: WebHarness, name: str
) -> None:
    _ = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        path = _path(web, services, client, name)
        first = client.get(path)
        tag = first.headers["etag"]
        same = client.get(path, headers={"if-none-match": f'W/{tag}, "other"'})
        other = client.get(path, headers={"if-none-match": '"other"'})
    assert (
        first.status_code,
        first.headers["cache-control"],
        same.status_code,
        same.content,
        same.headers["etag"],
        other.status_code,
        other.content == first.content,
    ) == (200, "no-cache", 304, b"", tag, 200, True)


def test_a_change_of_the_queue_changes_its_tag(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    with web.client(web.services()) as client:
        empty = client.get("/api/queue").headers["etag"]
        _ = client.post("/api/queue", json={"folders": [key(folder)]})
        queued = client.get("/api/queue", headers={"if-none-match": empty})
    assert (queued.status_code, queued.headers["etag"] != empty) == (200, True)


@pytest.mark.parametrize(
    ("method", "path", "status"),
    [("GET", f"/api/jobs/{UNKNOWN_JOB}", 404), ("POST", "/api/queue", 422)],
    ids=["error", "post"],
)
def test_an_error_or_a_change_is_not_tagged(
    web: WebHarness, method: str, path: str, status: int
) -> None:
    with web.client(web.services()) as client:
        response = client.request(method, path, json={})
    assert (response.status_code, response.headers.get("etag")) == (status, None)
