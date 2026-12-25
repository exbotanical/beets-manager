import os
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.plan.store import ResultStore
from beets_manager.interfaces.web.models import (
    CheckFailureView,
    DamagedCacheView,
    DamagedFramesView,
    FolderDetail,
    FolderList,
    FolderRow,
    FolderState,
    NoAudioView,
    NotAcceptedView,
    ReasonView,
    StopperView,
)
from tests.interfaces.cli.albums import release
from tests.interfaces.web.fixtures import FAILED_FRAMES
from tests.interfaces.web.harness import WebHarness, key

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.beets_env import BeetsEnv
    from tests.interfaces.web.fixtures import Environment


def _rows(client: TestClient) -> list[FolderRow]:
    return FolderList.model_validate_json(client.get("/api/folders").content).rows


def _utf8_row(
    row_id: str, name: str, state: FolderState, reason: ReasonView | None
) -> FolderRow:
    return FolderRow(
        id=row_id, name=name, not_utf8=False, raw_name=None, state=state, reason=reason
    )


DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])
EIGHTEEN = release("rel-18", "Steve Reich", "Music for 18 Musicians", ["Pulses"])


def test_the_rows_show_each_folder_s_plan_from_the_cache(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path)
    planned = web.folder("drumming", DRUMMING)
    pending = web.folder("eighteen", EIGHTEEN)
    empty = web.downloads / "empty"
    empty.mkdir()
    web.plan([planned])
    services = web.services()
    # A tool that ran would find no recording.
    web.recordings = []
    rows = _rows(web.client(services))
    assert rows == [
        _utf8_row(key(planned), "drumming", "accepted", None),
        _utf8_row(key(pending), "eighteen", "pending", None),
        _utf8_row(key(empty), "empty", "rejected", NoAudioView(kind="no_audio")),
    ]


def test_a_folder_of_paths_ignore_is_left_out(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    ignored = tmp_path / "downloads" / "incomplete"
    web = WebHarness(beets_env, tmp_path, f'paths.ignore = ["{ignored}"]')
    _ = web.folder("drumming", DRUMMING)
    _ = web.folder("incomplete", EIGHTEEN)
    rows = _rows(web.client(web.services()))
    assert [row.name for row in rows] == ["drumming"]


def test_an_undecodable_name_shows_its_cp1252_reading_and_its_bytes(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path)
    folder = web.folder(os.fsdecode(b"\xff"), DRUMMING)
    rows = _rows(web.client(web.services()))
    assert [(row.id, row.name, row.not_utf8, row.raw_name) for row in rows] == [
        (key(folder), "ÿ", True, "\\xff")
    ]


def test_without_web_folder_the_list_is_a_conflict(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = WebHarness(beets_env, tmp_path)
    text = web.config_file.read_text(encoding="utf-8")
    _ = web.config_file.write_text(
        "\n".join(line for line in text.splitlines() if "web.folder" not in line),
        encoding="utf-8",
    )
    assert web.client(web.services()).get("/api/folders").status_code == 409


def _detail(client: TestClient, folder: Path) -> FolderDetail:
    response = client.get(f"/api/folders/{key(folder)}")
    assert response.status_code == 200
    return FolderDetail.model_validate_json(response.content)


def _kinds(detail: FolderDetail) -> set[str]:
    return {file.kind for file in detail.files}


@pytest.mark.parametrize(
    ("name", "state", "not_utf8", "kinds"),
    [
        ("ready", "pending", False, {"audio"}),
        ("undecodable", "pending", True, {"audio"}),
        ("undecodable_scans", "rejected", True, {"note"}),
        ("skipped", "skipped", False, {"audio"}),
        ("empty", "rejected", False, set[str]()),
    ],
)
def test_a_folder_s_detail_lists_its_files_and_says_it_has_no_cached_plan(
    seeded: Environment,
    name: str,
    state: FolderState,
    *,
    not_utf8: bool,
    kinds: set[str],
) -> None:
    folders = seeded.folders
    folder = {
        "ready": folders.ready,
        "undecodable": folders.undecodable,
        "undecodable_scans": folders.undecodable_scans,
        "skipped": folders.skipped,
        "empty": folders.empty,
    }[name]
    with seeded.web.client(seeded.web.services()) as client:
        detail = _detail(client, folder)
    assert (
        detail.id,
        detail.state,
        detail.not_utf8,
        kinds <= _kinds(detail),
        detail.total_bytes == sum(file.size for file in detail.files),
        detail.cached,
        detail.match,
    ) == (key(folder), state, not_utf8, True, True, False, None)


def test_a_rejected_or_skipped_folder_s_detail_gives_its_reason(
    seeded: Environment,
) -> None:
    folders = seeded.folders
    with seeded.web.client(seeded.web.services()) as client:
        details = [_detail(client, f) for f in (folders.empty, folders.skipped)]
    cache_file = ResultStore(seeded.web.harness.dirs.lookup_results).path(
        folders.skipped
    )
    assert [(d.reason, d.components) for d in details] == [
        (NoAudioView(kind="no_audio"), []),
        (DamagedCacheView(kind="damaged_cache", file=str(cache_file)), []),
    ]


def test_a_failed_folder_s_detail_shows_its_cached_failure_and_findings(
    seeded: Environment,
) -> None:
    web = seeded.web
    services = web.services()
    folders = seeded.folders
    _ = web.start(services, [folders.overridable, folders.ready])
    services.queue.close()
    with web.client(services) as client:
        failed = _detail(client, folders.overridable)
        accepted = _detail(client, folders.ready)
    decode = next(c for c in failed.components if c.name == "decode")
    damaged = CheckFailureView(
        kind="check",
        path="01.flac",
        detail=DamagedFramesView(kind="damaged_frames", count=FAILED_FRAMES),
        others=0,
    )
    assert (
        failed.state,
        failed.reason,
        failed.cached,
        decode.outcome,
        decode.failure,
        len(decode.findings) > 0,
        accepted.state,
        accepted.match is not None and accepted.match.destination is not None,
    ) == (
        "failed",
        NotAcceptedView(
            kind="not_accepted",
            stoppers=[
                StopperView(
                    name="decode",
                    label="Audio decoding",
                    outcome="fail",
                    failure=damaged,
                    blocked_by=None,
                ),
            ],
        ),
        True,
        "fail",
        damaged,
        True,
        "accepted",
        True,
    )


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("0" * 64, 404),
        ("..%2F..%2Fetc%2Fpasswd", 404),
        ("%2E%2E", 422),
        ("A" * 64, 422),
    ],
    ids=["unknown", "traversal", "dot-dot", "not-hex"],
)
def test_a_folder_that_web_folder_does_not_list_is_refused(
    seeded: Environment, path: str, status: int
) -> None:
    with seeded.web.client(seeded.web.services()) as client:
        response = client.get(f"/api/folders/{path}")
    assert response.status_code == status


def _plan(web: WebHarness, folder: Path) -> None:
    web.plan([folder])


def _touch(web: WebHarness, folder: Path) -> None:
    del web
    _ = (folder / "notes.txt").write_text("added after the plan\n", encoding="utf-8")


@pytest.mark.parametrize(
    ("planned", "change", "states"),
    [
        (False, _plan, ("pending", "accepted")),
        (True, _touch, ("accepted", "stale")),
    ],
    ids=["results-stored", "files-changed"],
)
def test_a_listed_folder_shows_its_plan_as_it_is_after_a_change(
    beets_env: BeetsEnv,
    tmp_path: Path,
    *,
    planned: bool,
    change: Callable[[WebHarness, Path], None],
    states: tuple[FolderState, FolderState],
) -> None:
    web = WebHarness(beets_env, tmp_path)
    folder = web.folder("drumming", DRUMMING)
    if planned:
        web.plan([folder])
    with web.client(web.services()) as client:
        before = [row.state for row in _rows(client)]
        unchanged = [row.state for row in _rows(client)]
        change(web, folder)
        after = [row.state for row in _rows(client)]
    assert (before, unchanged, after) == ([states[0]], [states[0]], [states[1]])
