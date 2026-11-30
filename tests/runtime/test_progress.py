import time
from io import StringIO
from pathlib import Path
from threading import Event
from typing import TYPE_CHECKING

from rich.console import Console

from beets_manager.runtime.progress import (
    HeartbeatProgress,
    ProgressState,
    RichProgress,
    render_heartbeat,
)
from tests.terminal import Screen

if TYPE_CHECKING:
    from collections.abc import Callable


def test_heartbeat_names_counters_and_the_oldest_file() -> None:
    now = iter([100.0, 104.0, 130.0])
    state = ProgressState(clock=lambda: next(now))
    state.begin("checking", 3, 3_000_000)
    state.started(Path("/music/a.flac"))
    state.started(Path("/music/b.flac"))
    state.advanced(Path("/music/b.flac"), 1_000_000)
    assert render_heartbeat(state.snapshot(), "app") == (
        "app: checking 1 of 3 files, 1.0 MB of 3.0 MB; "
        "oldest in progress: /music/a.flac (30 s)"
    )


def test_heartbeat_without_files_in_progress() -> None:
    state = ProgressState()
    state.begin("hashing", 2, 2000)
    state.advanced(Path("/a"), 1000)
    state.advanced(Path("/b"), 1000)
    assert render_heartbeat(state.snapshot(), "app") == (
        "app: hashing 2 of 2 files, 2.0 kB of 2.0 kB"
    )


def test_heartbeat_thread_emits_lines_while_the_phase_runs() -> None:
    lines: list[str] = []
    progress = HeartbeatProgress(lines.append, 0.01, prefix="app", verbose=True)
    progress.begin("checking", 1, 10)
    while not lines:
        _ = Event().wait(0.01)
    progress.advanced(Path("/a.flac"), 10)
    progress.end()
    # The heartbeat thread may emit once more between the done line and end().
    assert (lines[0], "app: done /a.flac" in lines) == (
        "app: checking 0 of 1 files, 0 bytes of 10 bytes",
        True,
    )


FILE = Path("/music/a.flac")


def _terminal() -> tuple[StringIO, Console]:
    stream = StringIO()
    return stream, Console(file=stream, force_terminal=True, width=120)


def _wait_for(condition: Callable[[], bool]) -> bool:
    deadline = time.monotonic() + 5
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def test_a_phase_draws_one_region_with_a_row_per_item_in_progress() -> None:
    stream, console = _terminal()
    progress = RichProgress(console, prefix="app", verbose=False)
    progress.begin("checking", 2, 2_000_000)
    progress.started(FILE)

    def drawn() -> list[str]:
        return Screen(stream.getvalue()).lines()

    shown = _wait_for(lambda: any("a.flac" in line for line in drawn()))
    rows = drawn()
    progress.end()
    assert (shown, len(rows), "checking" in rows[0], "0/2 files" in rows[0]) == (
        True,
        2,
        True,
        True,
    )


def test_notices_between_phases_stay_on_the_screen() -> None:
    stream, console = _terminal()
    progress = RichProgress(console, prefix="app", verbose=False)
    console.out("before")
    for phase in ("hashing", "checking"):
        progress.begin(phase, 1, 10)
        progress.started(FILE)
        progress.advanced(FILE, 10)
        progress.end()
        console.out(f"after {phase}")
    assert Screen(stream.getvalue()).lines() == [
        "before",
        "after hashing",
        "after checking",
    ]


def test_verbose_lines_print_paths_as_written_above_the_region() -> None:
    stream, console = _terminal()
    progress = RichProgress(console, prefix="app", verbose=True)
    path = Path("/music/[2001] Album :smile:/a.flac")
    progress.begin("checking", 1, 10)
    progress.started(path)
    progress.advanced(path, 10)
    progress.end()
    assert Screen(stream.getvalue()).lines() == [f"app: done {path}"]
