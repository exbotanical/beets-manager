from io import StringIO
from pathlib import Path
from threading import Event

from rich.console import Console

from beets_manager.runtime.progress import (
    HeartbeatProgress,
    ProgressState,
    RichProgress,
    render_heartbeat,
)


def test_heartbeat_names_counters_and_the_oldest_file() -> None:
    now = iter([100.0, 104.0, 130.0])
    state = ProgressState(clock=lambda: next(now))
    state.begin("checking", 3, 3_000_000)
    state.started(Path("/music/a.flac"))
    state.started(Path("/music/b.flac"))
    state.advanced(Path("/music/b.flac"), 1_000_000)
    assert render_heartbeat(state.snapshot()) == (
        "beets-manager: checking 1 of 3 files, 1.0 MB of 3.0 MB; "
        "oldest in progress: /music/a.flac (30 s)"
    )


def test_heartbeat_without_files_in_progress() -> None:
    state = ProgressState()
    state.begin("hashing", 2, 2000)
    state.advanced(Path("/a"), 1000)
    state.advanced(Path("/b"), 1000)
    assert render_heartbeat(state.snapshot()) == (
        "beets-manager: hashing 2 of 2 files, 2.0 kB of 2.0 kB"
    )


def test_heartbeat_thread_emits_lines_while_the_phase_runs() -> None:
    lines: list[str] = []
    progress = HeartbeatProgress(lines.append, 0.01, verbose=True)
    progress.begin("checking", 1, 10)
    while not lines:
        _ = Event().wait(0.01)
    progress.advanced(Path("/a.flac"), 10)
    progress.end()
    # The heartbeat thread may emit once more between the done line and end().
    assert (lines[0], "beets-manager: done /a.flac" in lines) == (
        "beets-manager: checking 0 of 1 files, 0 bytes of 10 bytes",
        True,
    )


def test_rich_progress_prints_verbose_lines() -> None:
    stream = StringIO()
    console = Console(file=stream, force_terminal=True, width=120)
    progress = RichProgress(console, verbose=True)
    progress.begin("checking", 1, 10)
    progress.started(Path("/music/a.flac"))
    progress.advanced(Path("/music/a.flac"), 10)
    progress.end()
    assert "beets-manager: done /music/a.flac" in stream.getvalue()
