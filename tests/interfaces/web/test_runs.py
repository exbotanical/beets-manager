from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.models import (
    ACTIVE_PHASES,
    ChoiceView,
    Phase,
    RunView,
)
from tests.interfaces.cli.albums import release
from tests.interfaces.web.harness import WebHarness, key, run_of, view_of, wait_for
from tests.plugins.fakesource import FakeCatalog
from tests.workflows.test_identify import manual_sheet

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from fastapi.testclient import TestClient
    from httpx2 import Response

    from beets_manager.interfaces.web.run.manager import Run
    from beets_manager.interfaces.web.services import Services
    from tests.beets_env import BeetsEnv
    from tests.interfaces.web.fixtures import Environment

ACCEPTED = 202

DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _reviewing(client: TestClient, services: Services, folder: Path) -> str:
    response = client.post("/api/runs", json={"releases": [key(folder)]})
    assert response.status_code == 201
    wait_for(run_of(services), lambda run: run.phase is Phase.REVIEWING)
    return key(folder)


def test_a_second_start_is_refused_while_a_run_is_active(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        _ = _reviewing(client, services, folder)
        second = client.post("/api/runs", json={"releases": [key(folder)]})
        cancelled = client.post("/api/run/cancel", json={})
    assert (second.status_code, cancelled.status_code) == (409, 202)


def test_an_unknown_release_cannot_start_a_run(web: WebHarness) -> None:
    with web.client(web.services()) as client:
        response = client.post("/api/runs", json={"releases": ["0" * 64]})
    assert response.status_code == 422


def test_malware_takes_no_override(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        release_id = _reviewing(client, services, folder)
        response = client.post(
            f"/api/run/releases/{release_id}/overrides",
            json={"check": "malware", "enabled": True, "justification": "fine"},
        )
    assert response.status_code == 422


def test_text_that_names_no_release_is_refused(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    web.env.write_releases(FakeCatalog())
    services = web.services()
    with web.client(services) as client:
        release_id = _reviewing(client, services, folder)
        version = run_of(services).state.snapshot()[0]
        # The test source takes any text as an ID, as beets does for a source
        # without an ID pattern; blank text names nothing.
        response = client.post(
            f"/api/run/releases/{release_id}/identify", json={"answer": "  "}
        )
        after = run_of(services).state.snapshot()[0]
    assert (response.status_code, after) == (422, version)


def test_a_manual_sheet_is_stored_only_once_it_describes_the_release(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    web.env.write_releases(FakeCatalog())
    services = web.services()
    sheet = manual_sheet("bought on cassette")
    one_track = sheet[: sheet.index("[[tracks]]\ndisc = 1\nnumber = 2")]
    with web.client(services) as client:
        release_id = _reviewing(client, services, folder)
        drafted = client.get(f"/api/run/releases/{release_id}/manual")
        path = f"/api/run/releases/{release_id}/manual"
        refused = client.post(path, json={"text": one_track})
        stored_before = list(web.harness.dirs.manual_releases.glob("*.toml"))
        accepted = client.post(path, json={"text": sheet})
        stored = list(web.harness.dirs.manual_releases.glob("*.toml"))
    assert (
        drafted.status_code,
        refused.status_code,
        stored_before,
        accepted.status_code,
        len(stored),
    ) == (200, 422, [], 202, 1)


def test_a_submit_outside_a_review_is_a_conflict(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        _ = _reviewing(client, services, folder)
        _ = client.post("/api/run/cancel", json={})
        wait_for(run_of(services), lambda run: run.phase is Phase.CANCELLED)
        response = client.post("/api/run/submit", json={})
    assert response.status_code == 409


def test_the_server_s_shutdown_cancels_a_run_in_review(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        _ = _reviewing(client, services, folder)
    run = run_of(services)
    assert (run.phase, run.thread.is_alive()) == (Phase.CANCELLED, False)


def _started(client: TestClient, services: Services, *folders: Path) -> Run:
    """Start a run of ``folders`` and wait for its review."""
    ids = [key(folder) for folder in folders]
    assert client.post("/api/runs", json={"releases": ids}).status_code == 201
    run = run_of(services)
    wait_for(run, lambda started: started.phase is Phase.REVIEWING)
    return run


def _sent(run: Run, send: Callable[[], Response]) -> int:
    """Send a command; once it is accepted, wait until the worker has applied it."""
    version = run.state.snapshot()[0]
    status = send().status_code
    if status == ACCEPTED:
        wait_for(run, lambda sent: sent.state.snapshot()[0] > version)
    return status


def test_the_run_is_absent_until_one_starts(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        before = client.get("/api/run").status_code
        run = _started(client, services, seeded.folders.ready)
        view = RunView.model_validate_json(client.get("/api/run").content)
    assert (before, view.id, view.phase) == (404, run.id, Phase.REVIEWING)


@pytest.mark.parametrize(
    ("justification", "status", "section"),
    [("  ", 422, "failed"), ("a scratched pressing", 202, "ready")],
    ids=["blank", "given"],
)
def test_a_check_s_override_needs_a_justification(
    seeded: Environment, justification: str, status: int, section: str
) -> None:
    web = seeded.web
    folder = seeded.folders.overridable
    services = web.services()
    path = f"/api/run/releases/{key(folder)}/overrides"
    body = {"check": "decode", "enabled": True, "justification": justification}
    with web.client(services) as client:
        run = _started(client, services, folder)
        sent = _sent(run, lambda: client.post(path, json=body))
    assert (sent, view_of(run, folder).section) == (status, section)


def test_a_choice_is_stored_on_one_line_without_blank_genres(
    seeded: Environment,
) -> None:
    web = seeded.web
    folder = seeded.folders.replacing
    services = web.services()
    path = f"/api/run/releases/{key(folder)}/choice"
    body = {
        "category": " Electronic\n",
        "genres": ["Berlin  School", " ", "Ambient"],
        "replace": True,
        "include": False,
    }
    with web.client(services) as client:
        run = _started(client, services, folder)
        sent = _sent(run, lambda: client.put(path, json=body))
    assert (sent, view_of(run, folder).choice) == (
        202,
        ChoiceView(
            category="Electronic",
            genres=["Berlin School", "Ambient"],
            replace=True,
            include=False,
        ),
    )


@pytest.mark.parametrize(
    ("genre", "status", "added"),
    [(" Kosmische ", 202, ["Kosmische"]), (" \n", 422, [])],
    ids=["named", "blank"],
)
def test_an_added_genre_is_offered_unless_blank(
    seeded: Environment, genre: str, status: int, added: list[str]
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        run = _started(client, services, seeded.folders.ready)
        sent = _sent(run, lambda: client.post("/api/run/genres", json={"genre": genre}))
    view = run.state.snapshot()[1]
    offered = [option.name for option in view.genre_options]
    assert (sent, view.added_genres, set(added) <= set(offered)) == (
        status,
        added,
        True,
    )


@pytest.mark.parametrize("cancelled", [False, True], ids=["reviewing", "cancelled"])
def test_a_stop_outside_planning_and_applying_is_a_conflict(
    seeded: Environment, *, cancelled: bool
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        run = _started(client, services, seeded.folders.ready)
        if cancelled:
            _ = client.post("/api/run/cancel", json={})
            wait_for(run, lambda ended: ended.phase is Phase.CANCELLED)
        response = client.post("/api/run/stop", json={})
    assert response.status_code == 409


def test_a_second_stop_while_planning_aborts_the_run(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    stops: list[int] = []
    with web.client(services) as client:

        def stop_twice(_phase: str) -> None:
            if not stops:
                stops.extend(
                    client.post("/api/run/stop", json={}).status_code for _ in "12"
                )

        web.on_begin = stop_twice
        ids = [key(seeded.folders.ready)]
        _ = client.post("/api/runs", json={"releases": ids})
        run = run_of(services)
        wait_for(run, lambda ended: ended.phase not in ACTIVE_PHASES)
    assert (stops, run.phase, run.channels.shutdown.aborting) == (
        [202, 202],
        Phase.FINISHED,
        True,
    )


def _event_names(stream: str) -> list[str]:
    return [
        line.removeprefix("event: ")
        for line in stream.splitlines()
        if line.startswith("event: ")
    ]


def test_the_events_of_an_ended_run_resume_from_the_page_s_last_log_line(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        run = _started(client, services, seeded.folders.ready)
        _ = client.post("/api/run/cancel", json={})
        wait_for(run, lambda ended: ended.phase is Phase.CANCELLED)
        lines, _ = run.channels.log.lines_since(0)
        fresh = client.get("/api/run/events")
        resumed = client.get("/api/run/events", headers={"last-event-id": str(lines)})
        invalid = client.get("/api/run/events", headers={"last-event-id": "-1"})
    assert (
        _event_names(fresh.text),
        f"id: {lines}" in fresh.text,
        _event_names(resumed.text),
        invalid.status_code,
    ) == (
        ["state", "progress", "log", "end"],
        True,
        ["state", "progress", "end"],
        422,
    )


def _batch_status(
    seeded: Environment,
    folders: list[Path],
    body: dict[str, object],
    overrides: Sequence[dict[str, object]] = (),
) -> int:
    """Return the status of a batch of ``body`` on ``folders``, each override on all."""
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        _ = _started_all(client, services, folders)
        releases = [key(folder) for folder in folders]
        listed = [{**override, "releases": releases} for override in overrides]
        response = client.post(
            "/api/run/batch",
            json={"releases": releases, "overrides": listed, **body},
        )
    return response.status_code


def _started_all(client: TestClient, services: Services, folders: list[Path]) -> Run:
    ids = [key(folder) for folder in folders]
    assert client.post("/api/runs", json={"releases": ids}).status_code == 201
    run = run_of(services)
    wait_for(run, lambda started: started.phase is Phase.REVIEWING)
    return run


def test_a_batch_naming_a_release_outside_the_run_is_refused(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        _ = _started_all(client, services, [seeded.folders.ready])
        response = client.post(
            "/api/run/batch",
            json={"releases": [key(seeded.folders.ready), "0" * 64], "include": False},
        )
    assert response.status_code == 422


DECODE = {"check": "decode", "enabled": True, "justification": "scratched"}


@pytest.mark.parametrize(
    ("listed", "body", "overrides", "status"),
    [
        (["ready"], {}, [], 422),
        (["ready"], {}, [{"check": "malware", "enabled": True}], 422),
        (["overridable"], {}, [{**DECODE, "justification": " "}], 422),
        (["ready", "overridable"], {"category": "Jazz"}, [], 422),
        (["ready", "warned"], {"add_genres": ["Zeuhl"]}, [], 202),
        (["overridable"], {}, [DECODE], 202),
        (["ready", "overridable"], {}, [DECODE], 422),
    ],
    ids=[
        "changes-nothing",
        "malware",
        "blank-justification",
        "category-without-a-choice",
        "genre-on-ready-releases",
        "override",
        "override-of-a-release-without-the-failure",
    ],
)
def test_a_batch_is_refused_unless_every_release_takes_it(
    seeded: Environment,
    listed: list[str],
    body: dict[str, object],
    overrides: list[dict[str, object]],
    status: int,
) -> None:
    by_name = {
        "ready": seeded.folders.ready,
        "warned": seeded.folders.warned,
        "overridable": seeded.folders.overridable,
    }
    folders = [by_name[name] for name in listed]
    assert _batch_status(seeded, folders, body, overrides) == status


def test_a_batch_overrides_some_releases_and_changes_the_choice_of_others(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    ready, overridable = seeded.folders.ready, seeded.folders.overridable
    with web.client(services) as client:
        run = _started_all(client, services, [ready, overridable])
        response = client.post(
            "/api/run/batch",
            json={
                "releases": [key(ready)],
                "category": "Jazz",
                "overrides": [{**DECODE, "releases": [key(overridable)]}],
            },
        )
        wait_for(run, lambda r: view_of(r, overridable).section == "ready")
        views = {v.id: v for v in run.state.snapshot()[1].releases}
        undo = run.state.snapshot()[1].undo
        _ = client.post("/api/run/cancel", json={})
    chosen = views[key(ready)].choice
    assert (
        response.status_code,
        None if chosen is None else chosen.category,
        undo,
    ) == (202, "Jazz", "set category Jazz on 1 release; override decode on 1 release")


def test_undo_without_a_batch_is_a_conflict(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        _ = _started_all(client, services, [seeded.folders.ready])
        response = client.post("/api/run/undo", json={})
    assert response.status_code == 409


def test_a_batch_outside_the_review_is_a_conflict(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        _ = _started_all(client, services, [seeded.folders.ready])
        _ = client.post("/api/run/cancel", json={})
        wait_for(run_of(services), lambda ended: ended.phase is Phase.CANCELLED)
        response = client.post(
            "/api/run/batch",
            json={"releases": [key(seeded.folders.ready)], "include": False},
        )
    assert response.status_code == 409


def test_a_started_run_lists_each_release_as_planning_with_pending_segments(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    folders = [seeded.folders.ready, seeded.folders.warned]
    with web.client(services) as client:
        response = client.post(
            "/api/runs", json={"releases": [key(folder) for folder in folders]}
        )
        wait_for(run_of(services), lambda run: run.phase is Phase.REVIEWING)
        _ = client.post("/api/run/cancel", json={})
    view = RunView.model_validate_json(response.content)
    assert [
        (release.section, [(s.text, s.pending) for s in release.destination])
        for release in view.releases
    ] == [("planning", [("$albumartist", True), ("$album%aunique{}", True)])] * 2
