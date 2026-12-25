from typing import TYPE_CHECKING

from beets_manager.interfaces.web.models import (
    REVIEW_STATES,
    EnqueueResult,
    FolderList,
    JobDetail,
)
from tests.interfaces.web.harness import key, wait_for

if TYPE_CHECKING:
    from tests.interfaces.web.fixtures import Environment


def test_the_listed_folders_show_a_name_that_is_not_utf_8_and_each_refusal(
    seeded: Environment,
) -> None:
    web = seeded.web
    with web.client(web.services()) as client:
        listed = FolderList.model_validate_json(client.get("/api/folders").content)
    rows = {(row.name, row.state, row.not_utf8) for row in listed.rows}
    assert {
        ("Café Tacvba - Re", "pending", True),
        ("Café Tacvba - Re (scans)", "rejected", True),
        ("Popol Vuh - Hosianna Mantra", "skipped", False),
        ("Untitled", "rejected", False),
    } <= rows


def test_a_release_whose_name_is_not_utf_8_is_ready(seeded: Environment) -> None:
    web = seeded.web
    folder = seeded.folders.undecodable
    services = web.services()
    with web.client(services) as client:
        started = client.post("/api/queue", json={"folders": [key(folder)]})
        (job,) = EnqueueResult.model_validate_json(started.content).jobs
        wait_for(lambda: services.queue.job(job).state in REVIEW_STATES)
        response = client.get(f"/api/jobs/{job}")
    view = JobDetail.model_validate_json(response.content).release
    assert (started.status_code, response.status_code, view.section, view.name) == (
        201,
        200,
        "ready",
        "Café Tacvba - Re",
    )
