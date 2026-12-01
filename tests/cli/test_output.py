import time
from io import StringIO
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import AppError
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import RecordedRunner
from rich.console import Console

from beets_manager.cli import render
from beets_manager.cli.context import AppContext
from beets_manager.dirs import BeetsManagerDirs
from beets_manager.importing.apply import FailedAlbum
from beets_manager.importing.propose import FolderProposal, MusicBrainzStopped
from tests.settings import isolated_settings
from tests.terminal import Screen

if TYPE_CHECKING:
    from collections.abc import Callable

FILE = Path("/music/a.flac")
RED_BOLD = "\x1b[1;31m"
IMPORT = "beets-manager import"


def _context(tmp_path: Path, output: Console, notices: Console) -> AppContext:
    state = tmp_path / "state"
    return AppContext(
        settings=isolated_settings(tmp_path, "output.heartbeat_seconds = 0.01"),
        dirs=BeetsManagerDirs(state, state, state, state, state),
        runner=RecordedRunner([]),
        children=ChildRegistry(),
        shutdown=ShutdownController(lambda _: None),
        output=output,
        notices=notices,
    )


def _failed() -> FolderProposal:
    return FolderProposal(Path("/downloads/x"), None, "no candidates", None)


def _wait(condition: Callable[[], bool], seconds: float = 2) -> None:
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.01)


def test_results_printed_during_a_phase_stay_above_the_live_region(
    tmp_path: Path,
) -> None:
    # Two consoles on one terminal, as stdout and stderr are.
    screen = StringIO()
    output, notices = (
        Console(file=screen, force_terminal=True, width=120) for _ in range(2)
    )
    context = _context(tmp_path, output, notices)
    progress = context.progress()
    progress.begin("looking up releases", 1, 10, unit="folders")
    progress.started(FILE)
    _wait(lambda: "a.flac" in screen.getvalue())
    for line in render.proposal(_failed(), (), files=False):
        context.emit(line)
    drawn = len(screen.getvalue())
    # The display redraws itself at least once more before the phase ends.
    _wait(lambda: "a.flac" in screen.getvalue()[drawn:])
    progress.flushed(10)
    progress.finished(FILE)
    progress.end()
    assert Screen(screen.getvalue()).lines() == [
        "FAIL /downloads/x",
        "  reason    no candidates",
    ]


@pytest.mark.parametrize(
    ("terminal", "term", "heartbeat"),
    [(False, "xterm-256color", True), (True, "dumb", True), (True, "xterm", False)],
)
def test_heartbeat_lines_only_where_the_cursor_cannot_move(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    terminal: bool,
    term: str,
    heartbeat: bool,
) -> None:
    monkeypatch.setenv("TERM", term)
    stream = StringIO()
    notices = Console(file=stream, force_terminal=terminal, width=120)
    context = _context(tmp_path, Console(file=StringIO()), notices)
    progress = context.progress()
    progress.begin("checking", 1, 10)
    _wait(lambda: "checking 0 of 1 files" in stream.getvalue(), 0.3)
    progress.end()
    assert ("beets-manager: checking 0 of 1 files" in stream.getvalue()) is heartbeat


@pytest.mark.parametrize(
    ("terminal", "no_color", "coloured"),
    [(True, False, True), (True, True, False), (False, False, False)],
)
def test_outcome_markers_are_coloured_only_on_a_colour_terminal(
    tmp_path: Path, *, terminal: bool, no_color: bool, coloured: bool
) -> None:
    stream = StringIO()
    output = Console(file=stream, force_terminal=terminal, no_color=no_color)
    context = _context(tmp_path, output, Console(file=StringIO()))
    context.emit(render.proposal(_failed(), (), files=False)[0])
    text = stream.getvalue()
    assert (RED_BOLD in text, Screen(text).lines()) == (
        coloured,
        ["FAIL /downloads/x"],
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (AppError("the lock is held"), "the lock is held"),
        (OSError(28, "No space left on device"), "[Errno 28] No space left on device"),
        (ValueError("a detail of the defect"), "unexpected ValueError"),
        (KeyError("album"), "unexpected KeyError"),
    ],
)
def test_failed_album_names_only_the_type_of_an_unexpected_error(
    error: Exception, reason: str
) -> None:
    line = render.failed_album(FailedAlbum(Path("/downloads/x"), error))
    assert line == f"  /downloads/x: failed: {reason}"


@pytest.mark.parametrize(
    ("proposed", "failed", "stopped", "expected"),
    [
        (3, [], False, f"every folder of 3 passed; import them with {IMPORT} --apply"),
        (2, [], False, "proposed 2 of 3 folders; interrupted"),
        (2, [], True, "proposed 2 of 3 folders; stopped after MusicBrainz errors"),
        (
            2,
            [_failed()],
            True,
            f"1 of 3 folders failed; fix or remove them, then run {IMPORT} again:",
        ),
    ],
    ids=["passed", "interrupted", "stopped", "failed-and-stopped"],
)
def test_propose_summary(
    proposed: int, failed: list[FolderProposal], *, stopped: bool, expected: str
) -> None:
    assert render.propose_summary(3, proposed, failed, stopped=stopped) == expected


def test_a_musicbrainz_stop_names_the_flag_that_matches_the_remaining_folders() -> None:
    stopped = MusicBrainzStopped(errors=2, remaining=(Path("/downloads/c"),))
    assert render.musicbrainz_stopped(stopped) == (
        "MusicBrainz failed on 2 folders in a row, so the run stopped before 1 folder;"
        " match each folder below with beets-manager import --no-musicbrainz:"
    )
