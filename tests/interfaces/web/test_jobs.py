from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.models import (
    PLANNING_STATES,
    ChoiceView,
    EnqueueResult,
    FolderName,
    JobDetail,
    JobsRefused,
    JobState,
    QueueView,
    RefusedJobsView,
)
from tests.interfaces.cli.albums import release
from tests.interfaces.web.gates import Gates, gated_contexts
from tests.interfaces.web.harness import WebHarness, key, wait_for
from tests.plugins.fakesource import FakeCatalog
from tests.workflows.test_identify import manual_sheet

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from fastapi.testclient import TestClient

    from beets_manager.interfaces.web.models import JobSummary, ReleaseView
    from beets_manager.interfaces.web.services import Services
    from tests.beets_env import BeetsEnv
    from tests.interfaces.web.fixtures import Environment

DONE = 204
DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
UNKNOWN_JOB = "0" * 32
DECODE = {"check": "decode", "enabled": True, "justification": "scratched"}


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    return WebHarness(beets_env, tmp_path)


def _queued(client: TestClient, *folders: Path) -> list[str]:
    """Queue ``folders`` and return their jobs' IDs."""
    response = client.post("/api/queue", json={"folders": [key(f) for f in folders]})
    assert response.status_code == 201
    return EnqueueResult.model_validate_json(response.content).jobs


def _planned(client: TestClient, services: Services, *folders: Path) -> list[str]:
    """Queue ``folders`` and wait until each job is planned."""
    ids = _queued(client, *folders)
    wait_for(
        lambda: all(services.queue.job(i).state not in PLANNING_STATES for i in ids)
    )
    return ids


def _job(client: TestClient, job_id: str) -> JobSummary:
    view = QueueView.model_validate_json(client.get("/api/queue").content)
    return next(job for job in view.jobs if job.id == job_id)


def _release(client: TestClient, job_id: str) -> ReleaseView:
    response = client.get(f"/api/jobs/{job_id}")
    return JobDetail.model_validate_json(response.content).release


def test_the_queue_is_empty_until_a_folder_is_queued(seeded: Environment) -> None:
    web = seeded.web
    with web.client(web.services()) as client:
        view = QueueView.model_validate_json(client.get("/api/queue").content)
    assert (view.jobs, view.sources, view.undo) == ([], "FakeSource", None)


def test_a_folder_with_a_live_job_is_skipped_and_the_others_are_queued(
    web: WebHarness,
) -> None:
    one = web.folder("one", DRUMMING)
    two = web.folder("two", TRAINS)
    services = web.services()
    with web.client(services) as client:
        (first,) = _planned(client, services, one)
        both = client.post("/api/queue", json={"folders": [key(one), key(two)]})
        cancelled = client.post("/api/queue/cancel", json={"jobs": [first]})
        again = client.post("/api/queue", json={"folders": [key(one)]})
    queued = EnqueueResult.model_validate_json(both.content)
    requeued = EnqueueResult.model_validate_json(again.content)
    assert (
        both.status_code,
        len(queued.jobs),
        queued.skipped,
        cancelled.status_code,
        len(requeued.jobs),
        requeued.skipped,
    ) == (201, 1, [FolderName(id=key(one), name="one")], DONE, 1, [])


def test_an_unknown_folder_cannot_be_queued(web: WebHarness) -> None:
    with web.client(web.services()) as client:
        response = client.post("/api/queue", json={"folders": ["0" * 64]})
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("job", "status"), [(UNKNOWN_JOB, 404), ("not-a-job", 422)], ids=["id", "pattern"]
)
def test_a_job_that_the_queue_lacks_is_not_found(
    web: WebHarness, job: str, status: int
) -> None:
    choice: dict[str, object] = {"category": "", "genres": [], "replace": False}
    with web.client(web.services()) as client:
        response = client.put(f"/api/jobs/{job}/choice", json=choice)
    assert response.status_code == status


def test_malware_takes_no_override(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        response = client.post(
            f"/api/jobs/{job}/overrides",
            json={"check": "malware", "enabled": True, "justification": "fine"},
        )
    assert response.status_code == 422


TRAINS = release("rel-trains", "Steve Reich", "Different Trains", ["America"])


def test_a_folder_queued_with_a_release_id_is_matched_to_that_release(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    _ = web.folder("two", TRAINS)
    services = web.services()
    body = {"folders": [key(folder)], "release_id": " rel-trains "}
    with web.client(services) as client:
        response = client.post("/api/queue", json=body)
        (job,) = EnqueueResult.model_validate_json(response.content).jobs
        wait_for(lambda: services.queue.job(job).state not in PLANNING_STATES)
        match = _release(client, job).match
    assert (response.status_code, None if match is None else match.release_id) == (
        201,
        "rel-trains",
    )


@pytest.mark.parametrize(
    ("folders", "release_id"),
    [(("one", "two"), "rel-trains"), (("one",), "  ")],
    ids=["several-folders", "blank-id"],
)
def test_a_release_id_for_several_folders_or_naming_nothing_queues_nothing(
    web: WebHarness, folders: Sequence[str], release_id: str
) -> None:
    paths = {"one": web.folder("one", DRUMMING), "two": web.folder("two", TRAINS)}
    services = web.services()
    body = {"folders": [key(paths[name]) for name in folders], "release_id": release_id}
    with web.client(services) as client:
        response = client.post("/api/queue", json=body)
        jobs = QueueView.model_validate_json(client.get("/api/queue").content).jobs
    assert (response.status_code, jobs) == (422, [])


def test_text_that_names_no_release_is_refused(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    web.env.write_releases(FakeCatalog())
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        version = services.queue.progress()[0]
        # The test source takes any text as an ID, as beets does for a source
        # without an ID pattern; blank text names nothing.
        response = client.post(f"/api/jobs/{job}/identify", json={"answer": "  "})
        after = services.queue.progress()[0]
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
        (job,) = _planned(client, services, folder)
        path = f"/api/jobs/{job}/manual"
        drafted = client.get(path)
        refused = client.post(path, json={"text": one_track})
        stored_before = list(web.harness.dirs.manual_releases.glob("*.toml"))
        accepted = client.post(path, json={"text": sheet})
        stored = list(web.harness.dirs.manual_releases.glob("*.toml"))
        state = services.queue.job(job).state
    assert (
        drafted.status_code,
        refused.status_code,
        stored_before,
        accepted.status_code,
        len(stored),
        state,
    ) == (200, 422, [], DONE, 1, JobState.READY)


def test_a_command_or_an_import_of_a_job_outside_its_review_is_a_conflict(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        _ = client.post("/api/queue/cancel", json={"jobs": [job]})
        choice: dict[str, object] = {"category": "", "genres": [], "replace": False}
        responses = [
            client.put(f"/api/jobs/{job}/choice", json=choice),
            client.post("/api/queue/import", json={"jobs": [job]}),
            client.post("/api/queue/cancel", json={"jobs": [job]}),
            client.post("/api/queue/batch", json={"jobs": [job], "replace": True}),
            client.post(f"/api/jobs/{job}/rerun", json={"checks": []}),
        ]
    refusals = [
        (response.status_code, JobsRefused.model_validate_json(response.content).detail)
        for response in responses
    ]
    assert refusals == [
        (409, RefusedJobsView(kind=kind, names=["one"]))
        for kind in (
            "not_in_review",
            "not_ready",
            "not_cancellable",
            "not_in_review",
            "not_in_review",
        )
    ]


def test_a_rerun_of_an_unknown_check_is_refused(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        response = client.post(f"/api/jobs/{job}/rerun", json={"checks": ["nosuch"]})
    assert response.status_code == 422


def test_a_rerun_looks_the_release_up_again_and_its_job_returns_to_review(
    web: WebHarness,
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        ready = _job(client, job).state
        # Only a lookup sees that the catalog no longer has the release.
        web.env.write_releases(FakeCatalog())
        status = client.post(
            f"/api/jobs/{job}/rerun", json={"checks": ["match"]}
        ).status_code
        wait_for(lambda: services.queue.job(job).state not in PLANNING_STATES)
        rerun = _job(client, job).state
    assert (ready, status, rerun) == (JobState.READY, DONE, JobState.UNIDENTIFIED)


@pytest.mark.parametrize(
    ("rerun", "expected"),
    [(False, JobState.READY), (True, JobState.UNIDENTIFIED)],
    ids=["cached", "rerun"],
)
def test_a_folder_queued_to_rerun_ignores_its_cached_results(
    web: WebHarness, *, rerun: bool, expected: JobState
) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (first,) = _planned(client, services, folder)
        _ = client.post("/api/queue/cancel", json={"jobs": [first]})
        web.env.write_releases(FakeCatalog())
        body = {"folders": [key(folder)], "rerun": rerun}
        assert client.post("/api/queue", json=body).status_code == 201
        job = _job_of(client, first)
        wait_for(lambda: services.queue.job(job).state not in PLANNING_STATES)
        state = _job(client, job).state
    assert state == expected


def _job_of(client: TestClient, other: str) -> str:
    """Return the job of the queue that is not ``other``."""
    view = QueueView.model_validate_json(client.get("/api/queue").content)
    return next(job.id for job in view.jobs if job.id != other)


def test_the_server_s_shutdown_cancels_the_jobs_in_review(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
    assert services.queue.job(job).state is JobState.CANCELLED


def test_an_imported_job_ends_and_clear_removes_it(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, folder)
        submitted = client.post("/api/queue/import", json={"jobs": [job]})
        wait_for(lambda: services.queue.job(job).state is JobState.IMPORTED)
        cleared = client.post("/api/queue/clear", json={})
        jobs = QueueView.model_validate_json(client.get("/api/queue").content).jobs
    assert (submitted.status_code, cleared.status_code, jobs) == (DONE, DONE, [])


def test_cancel_all_cancels_each_job_that_has_not_begun_importing(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    folders = seeded.folders
    with web.client(services) as client:
        jobs = _planned(client, services, folders.ready, folders.overridable)
        response = client.post("/api/queue/cancel", json={"all": True})
        ended = [services.queue.job(job).state for job in jobs]
    assert (response.status_code, ended) == (DONE, [JobState.CANCELLED] * 2)


@pytest.mark.parametrize(
    ("justification", "status", "state"),
    [("  ", 422, JobState.FAILED), ("a scratched pressing", DONE, JobState.READY)],
    ids=["blank", "given"],
)
def test_a_check_s_override_needs_a_justification(
    seeded: Environment, justification: str, status: int, state: JobState
) -> None:
    web = seeded.web
    services = web.services()
    body = {"check": "decode", "enabled": True, "justification": justification}
    with web.client(services) as client:
        (job,) = _planned(client, services, seeded.folders.overridable)
        sent = client.post(f"/api/jobs/{job}/overrides", json=body).status_code
        after = _job(client, job).state
    assert (sent, after) == (status, state)


def test_a_choice_is_stored_on_one_line_in_order_without_blank_genres(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    body = {
        "category": " Electronic\n",
        "genres": ["Berlin  School", " ", "Ambient", "Kosmische"],
        "replace": True,
    }
    with web.client(services) as client:
        (job,) = _planned(client, services, seeded.folders.replacing)
        sent = client.put(f"/api/jobs/{job}/choice", json=body).status_code
        choice = _release(client, job).choice
    assert (sent, choice) == (
        DONE,
        ChoiceView(
            category="Electronic",
            genres=["Berlin School", "Ambient", "Kosmische"],
            replace=True,
        ),
    )


@pytest.mark.parametrize(("replace", "replaces"), [(True, True), (False, False)])
def test_a_choice_grows_the_job_s_revision_and_its_summary_names_the_replacement(
    seeded: Environment, *, replace: bool, replaces: bool
) -> None:
    web = seeded.web
    services = web.services()
    body = {"category": "Jazz", "genres": ["Zeuhl"], "replace": replace}
    with web.client(services) as client:
        (job,) = _planned(client, services, seeded.folders.replacing)
        before = _job(client, job).revision
        _ = client.put(f"/api/jobs/{job}/choice", json=body)
        summary = _job(client, job)
        detail = JobDetail.model_validate_json(client.get(f"/api/jobs/{job}").content)
    assert (
        summary.revision > before,
        detail.revision == summary.revision,
        detail.release.choice,
        summary.replacement is not None,
    ) == (
        True,
        True,
        ChoiceView(category="Jazz", genres=["Zeuhl"], replace=replace),
        replaces,
    )


def test_an_unknown_job_has_no_detail(seeded: Environment) -> None:
    web = seeded.web
    with web.client(web.services()) as client:
        response = client.get(f"/api/jobs/{UNKNOWN_JOB}")
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("genre", "status", "added"),
    [(" Kosmische ", DONE, ["Kosmische"]), (" \n", 422, [])],
    ids=["named", "blank"],
)
def test_an_added_genre_is_offered_unless_blank(
    seeded: Environment, genre: str, status: int, added: list[str]
) -> None:
    web = seeded.web
    with web.client(web.services()) as client:
        sent = client.post("/api/queue/genres", json={"genre": genre}).status_code
        view = QueueView.model_validate_json(client.get("/api/queue").content)
    offered = [option.name for option in view.genre_options]
    assert (sent, view.added_genres, set(added) <= set(offered)) == (
        status,
        added,
        True,
    )


def _event_names(stream: str) -> list[str]:
    return [
        line.removeprefix("event: ")
        for line in stream.splitlines()
        if line.startswith("event: ")
    ]


def test_the_events_resume_from_the_page_s_last_log_line(seeded: Environment) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        _ = _planned(client, services, seeded.folders.ready)
        lines, _ = services.queue.log.lines_since(0)
        web.control.stopped = True
        fresh = client.get("/api/queue/events")
        resumed = client.get("/api/queue/events", headers={"last-event-id": str(lines)})
        invalid = client.get("/api/queue/events", headers={"last-event-id": "-1"})
    assert (
        _event_names(fresh.text),
        f"id: {lines}" in fresh.text,
        _event_names(resumed.text),
        invalid.status_code,
    ) == (["state", "progress", "log"], True, ["state", "progress"], 422)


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
        jobs = _planned(client, services, *folders)
        listed = [{**override, "jobs": jobs} for override in overrides]
        response = client.post(
            "/api/queue/batch", json={"jobs": jobs, "overrides": listed, **body}
        )
    return response.status_code


def test_a_batch_naming_a_job_outside_the_queue_is_refused(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        (job,) = _planned(client, services, seeded.folders.ready)
        response = client.post(
            "/api/queue/batch", json={"jobs": [job, UNKNOWN_JOB], "replace": True}
        )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("listed", "body", "overrides", "status"),
    [
        (["ready"], {}, [], 422),
        (["ready"], {}, [{"check": "malware", "enabled": True}], 422),
        (["overridable"], {}, [{**DECODE, "justification": " "}], 422),
        (["ready", "overridable"], {"category": "Jazz"}, [], 422),
        (["ready", "warned"], {"add_genres": ["Zeuhl", "Krautrock"]}, [], DONE),
        (["overridable"], {}, [DECODE], DONE),
        (["ready", "overridable"], {}, [DECODE], 422),
    ],
    ids=[
        "changes-nothing",
        "malware",
        "blank-justification",
        "category-without-a-choice",
        "genres-on-ready-jobs",
        "override",
        "override-of-a-job-without-the-failure",
    ],
)
def test_a_batch_is_refused_unless_every_job_takes_it(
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


def test_a_batch_overrides_some_jobs_and_changes_the_choice_of_others(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    with web.client(services) as client:
        ready, overridable = _planned(
            client, services, seeded.folders.ready, seeded.folders.overridable
        )
        response = client.post(
            "/api/queue/batch",
            json={
                "jobs": [ready],
                "category": "Jazz",
                "overrides": [{**DECODE, "jobs": [overridable]}],
            },
        )
        view = QueueView.model_validate_json(client.get("/api/queue").content)
        chosen = _release(client, ready).choice
    jobs = {job.id: job for job in view.jobs}
    assert (
        response.status_code,
        None if chosen is None else chosen.category,
        jobs[overridable].state,
        view.undo,
    ) == (
        DONE,
        "Jazz",
        JobState.READY,
        "set category Jazz on 1 release; override decode on 1 release",
    )


def test_undo_without_a_batch_is_a_conflict(seeded: Environment) -> None:
    web = seeded.web
    with web.client(web.services()) as client:
        response = client.post("/api/queue/undo", json={})
    assert response.status_code == 409


def test_a_queued_folder_lists_its_release_as_planning_with_pending_segments(
    seeded: Environment,
) -> None:
    web = seeded.web
    gates = Gates(lambda: False)
    gates.set("hashing", closed=True)
    services = web.services(gated_contexts(web.context, gates))
    folders = [seeded.folders.ready, seeded.folders.warned]
    with web.client(services) as client:
        _ = client.post(
            "/api/queue", json={"folders": [key(folder) for folder in folders]}
        )
        view = QueueView.model_validate_json(client.get("/api/queue").content)
        gates.set("hashing", closed=False)
    assert [
        (job.section, [(s.text, s.pending) for s in job.destination])
        for job in view.jobs
    ] == [("planning", [("$albumartist", True), ("$album%aunique{}", True)])] * 2
