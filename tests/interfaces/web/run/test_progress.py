from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.scan import ScannedFile

from beets_manager.actions.import_.apply import AlbumStage
from beets_manager.core.checks.engine import CHECKING, HASHING, SCANNING
from beets_manager.core.plan.components.lookups import LOOKING_UP
from beets_manager.core.releases.release import Release
from beets_manager.interfaces.web.models import ReleaseStage
from beets_manager.interfaces.web.run.progress import PerReleaseProgress

if TYPE_CHECKING:
    from collections.abc import Callable

    from music_manager_runtime.progress import ProgressSink

IMPORT_PHASE = "album 1/1: copying and tagging"
LIBRARY = Path("/music/library.db")
COPY = Path("/music/A/01.flac")


@dataclass(frozen=True, slots=True)
class Releases:
    a: Release
    b: Release


def _release(folder: Path) -> Release:
    files: list[ScannedFile] = []
    for name in ("01.flac", "02.flac"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(b"fLaC")
        files.append(ScannedFile(path, FileStamp.of(path)))
    return Release(folder, tuple(files))


@pytest.fixture
def releases(tmp_path: Path) -> Releases:
    return Releases(_release(tmp_path / "a"), _release(tmp_path / "b"))


def _hash_one(sink: ProgressSink, releases: Releases) -> None:
    sink.begin(HASHING, 4, 16)
    sink.started(releases.a.files[0].path)
    sink.finished(releases.a.files[0].path)


def _scan_one_then_end(sink: ProgressSink, releases: Releases) -> None:
    sink.begin(SCANNING, 4, 16)
    sink.finished(releases.a.files[0].path)
    sink.end()


def _look_up(sink: ProgressSink, releases: Releases) -> None:
    sink.begin(LOOKING_UP, 2, 16, unit="releases")
    sink.started(releases.a.path)


def _copy_library(sink: ProgressSink, releases: Releases) -> None:
    del releases
    sink.begin(HASHING, 1, 10)
    sink.started(LIBRARY)
    sink.finished(LIBRARY)
    sink.end()


def _import_one_file(sink: ProgressSink, releases: Releases) -> None:
    del releases
    sink.begin(IMPORT_PHASE, 2, 8)
    sink.started(COPY)
    sink.flushed(4)
    sink.finished(COPY)


def _checked_after_planned(progress: PerReleaseProgress, releases: Releases) -> None:
    progress.mark(releases.a.path, ReleaseStage.PLANNED)
    progress.begin(CHECKING, 2, 8)
    progress.finished(releases.a.files[0].path)


def _importing(progress: PerReleaseProgress, releases: Releases) -> None:
    progress.album(releases.a.path, AlbumStage.IMPORTING)
    _import_one_file(progress, releases)


def _imported(progress: PerReleaseProgress, releases: Releases) -> None:
    _importing(progress, releases)
    progress.end()
    progress.album(releases.a.path, AlbumStage.IMPORTED)


def _failed(progress: PerReleaseProgress, releases: Releases) -> None:
    progress.album(releases.a.path, AlbumStage.IMPORTING)
    progress.album(releases.a.path, AlbumStage.FAILED)


def _vanished(progress: PerReleaseProgress, releases: Releases) -> None:
    progress.album(releases.a.path, AlbumStage.VANISHED)


QUEUED = (ReleaseStage.QUEUED, 0, 0)


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        (_hash_one, [(ReleaseStage.HASHING, 1, 2), QUEUED]),
        (_scan_one_then_end, [(ReleaseStage.SCANNING, 2, 2), QUEUED]),
        (_look_up, [(ReleaseStage.LOOKING_UP, 0, 0), QUEUED]),
        (_checked_after_planned, [(ReleaseStage.PLANNED, 0, 0), QUEUED]),
        (_copy_library, [QUEUED, QUEUED]),
        (_importing, [(ReleaseStage.IMPORTING, 1, 2), QUEUED]),
        (_imported, [(ReleaseStage.IMPORTED, 1, 2), QUEUED]),
        (_failed, [(ReleaseStage.ERROR, 0, 0), QUEUED]),
        (_vanished, [(ReleaseStage.SKIPPED, 0, 0), QUEUED]),
    ],
    ids=[
        "hashing",
        "scan-ends-counted",
        "looking-up",
        "planned-stays",
        "library-copy",
        "importing",
        "imported",
        "failed",
        "vanished",
    ],
)
def test_each_release_s_row_follows_the_calls_that_name_its_files(
    releases: Releases,
    calls: Callable[[PerReleaseProgress, Releases], None],
    expected: list[tuple[ReleaseStage, int, int]],
) -> None:
    progress = PerReleaseProgress((releases.a, releases.b))
    calls(progress, releases)
    rows = [(row.stage, row.done, row.total) for row in progress.releases()]
    assert rows == expected


@pytest.mark.parametrize(
    "calls",
    [_hash_one, _scan_one_then_end, _look_up, _copy_library, _import_one_file],
    ids=["hashing", "scan", "looking-up", "library-copy", "importing"],
)
def test_the_run_s_progress_is_that_of_a_plain_progress_state(
    releases: Releases, calls: Callable[[ProgressSink, Releases], None]
) -> None:
    plain = ProgressState(clock=lambda: 0)
    per_release = PerReleaseProgress((releases.a, releases.b), clock=lambda: 0)
    calls(plain, releases)
    calls(per_release, releases)
    assert per_release.snapshot() == plain.snapshot()
