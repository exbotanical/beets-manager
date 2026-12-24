from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.progress import ProgressState

from beets_manager.actions.import_.apply import AlbumStage
from beets_manager.core.checks.engine import CHECKING, HASHING, SCANNING
from beets_manager.core.plan.components.lookups import LOOKING_UP
from beets_manager.interfaces.web.models import JobState
from beets_manager.interfaces.web.queue.progress import JobProgress
from beets_manager.workflows.library import COPYING

if TYPE_CHECKING:
    from collections.abc import Callable

    from music_manager_runtime.progress import ProgressSink

IMPORT_PHASE = "album 1/1: copying and tagging"
FOLDER = Path("/downloads/a")
FIRST = FOLDER / "01.flac"
SECOND = FOLDER / "02.flac"
LIBRARY = Path("/music/library.db")
COPY = Path("/music/A/01.flac")


def _hash_one(sink: ProgressSink) -> None:
    sink.begin(HASHING, 2, 16)
    sink.started(FIRST)
    sink.finished(FIRST)


def _scan_one_then_end(sink: ProgressSink) -> None:
    sink.begin(SCANNING, 2, 16)
    sink.finished(FIRST)
    sink.end()


def _hash_then_check(sink: ProgressSink) -> None:
    _hash_one(sink)
    sink.finished(SECOND)
    sink.end()
    sink.begin(CHECKING, 2, 16)


def _look_up(sink: ProgressSink) -> None:
    sink.begin(LOOKING_UP, 1, 16, unit="releases")
    sink.started(FOLDER)


def _copy_library(sink: ProgressSink) -> None:
    sink.begin(COPYING, 1, 10)
    sink.started(LIBRARY)
    sink.finished(LIBRARY)
    sink.end()


def _import_one_file(sink: ProgressSink) -> None:
    sink.begin(IMPORT_PHASE, 2, 8)
    sink.started(COPY)
    sink.flushed(4)
    sink.finished(COPY)


def _importing(progress: JobProgress) -> None:
    progress.album(FOLDER, AlbumStage.IMPORTING)
    _import_one_file(progress)


def _imported(progress: JobProgress) -> None:
    _importing(progress)
    progress.end()
    progress.album(FOLDER, AlbumStage.IMPORTED)


def _vanished(progress: JobProgress) -> None:
    _ = progress.mark(JobState.IMPORTING)
    progress.album(FOLDER, AlbumStage.VANISHED)


def _hashed_after_cancel(progress: JobProgress) -> None:
    _ = progress.mark(JobState.CANCELLED)
    _hash_one(progress)


def _marked_preparing(progress: JobProgress) -> None:
    _hash_one(progress)
    _ = progress.mark(JobState.PREPARING)


@pytest.mark.parametrize(
    ("calls", "expected"),
    [
        (_hash_one, (JobState.HASHING, 1, 2)),
        (_scan_one_then_end, (JobState.SCANNING, 2, 2)),
        (_hash_then_check, (JobState.CHECKING, 0, 2)),
        (_look_up, (JobState.LOOKING_UP, 0, 0)),
        (_copy_library, (JobState.QUEUED, 0, 0)),
        (_marked_preparing, (JobState.PREPARING, 0, 0)),
        (_importing, (JobState.IMPORTING, 1, 2)),
        (_imported, (JobState.IMPORTING, 1, 2)),
        (_vanished, (JobState.IMPORTING, 0, 0)),
        (_hashed_after_cancel, (JobState.CANCELLED, 0, 0)),
    ],
    ids=[
        "hashing",
        "scan-ends-counted",
        "next-phase-counts-afresh",
        "looking-up",
        "library-copy",
        "marked",
        "importing",
        "imported-until-the-queue-ends-it",
        "vanished-until-the-queue-ends-it",
        "ended-stays",
    ],
)
def test_the_job_s_state_follows_the_calls_of_its_own_work(
    calls: Callable[[JobProgress], None], expected: tuple[JobState, int, int]
) -> None:
    progress = JobProgress()
    calls(progress)
    stage = progress.stage
    assert (stage.state, stage.done, stage.total) == expected


def test_an_ended_job_takes_no_other_state() -> None:
    progress = JobProgress()
    marks = [progress.mark(JobState.IMPORTED), progress.mark(JobState.READY)]
    assert (marks, progress.stage.state) == ([True, False], JobState.IMPORTED)


@pytest.mark.parametrize(
    "calls",
    [_hash_one, _scan_one_then_end, _look_up, _copy_library, _import_one_file],
    ids=["hashing", "scan", "looking-up", "library-copy", "importing"],
)
def test_the_job_s_progress_is_that_of_a_plain_progress_state(
    calls: Callable[[ProgressSink], None],
) -> None:
    plain = ProgressState(clock=lambda: 0)
    job = JobProgress(clock=lambda: 0)
    calls(plain)
    calls(job)
    assert job.snapshot() == plain.snapshot()
