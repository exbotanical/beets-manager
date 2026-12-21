import asyncio
import queue
from typing import TYPE_CHECKING

import pytest
from fastapi.sse import ServerSentEvent
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.scan import ScannedFile
from music_manager_runtime.signals import ShutdownController

from beets_manager.core.releases.release import Release
from beets_manager.interfaces.web.events import run_events
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import (
    LogLines,
    Phase,
    ProgressView,
    ReleaseProgressView,
    ReleaseStage,
    RunView,
)
from beets_manager.interfaces.web.run.log import RunLog
from beets_manager.interfaces.web.run.progress import PerReleaseProgress
from beets_manager.interfaces.web.run.state import RunState
from beets_manager.interfaces.web.run.worker import RunChannels
from tests.interfaces.web.harness import FakeControl

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


def _channels(releases: Sequence[Release] = ()) -> RunChannels:
    return RunChannels(
        id="run",
        shutdown=ShutdownController(lambda _: None),
        log=RunLog(),
        progress=PerReleaseProgress(releases),
        commands=queue.Queue(),
        state=RunState(RunView(id="run", phase=Phase.PLANNING), {}),
    )


def _stream(
    channels: RunChannels,
    control: FakeControl,
    after_first: Callable[[], None] = lambda: None,
    logged: int = 0,
) -> list[ServerSentEvent]:
    async def collect() -> list[ServerSentEvent]:
        events: list[ServerSentEvent] = []
        async for event in run_events(channels, control, logged, tick=0):
            if not events:
                after_first()
            events.append(event)
        return events

    return asyncio.run(collect())


def _events(
    channels: RunChannels,
    control: FakeControl,
    after_first: Callable[[], None] = lambda: None,
) -> list[tuple[str | None, str | None, str | None]]:
    events = _stream(channels, control, after_first)
    return [(event.event, event.raw_data, event.id) for event in events]


def _finish(channels: RunChannels) -> None:
    channels.state.publish(RunView(id="run", phase=Phase.FINISHED))


def test_the_events_follow_the_run_until_it_ends() -> None:
    channels = _channels()
    _ = channels.log.write("planning\n")
    events = _events(channels, FakeControl(), lambda: _finish(channels))
    assert events == [
        ("state", "0", None),
        ("progress", None, None),
        ("log", None, "1"),
        ("state", "1", None),
        ("progress", None, None),
        ("end", "finished", None),
    ]


def test_the_events_end_when_the_server_stops() -> None:
    events = _events(_channels(), FakeControl(stopped=True))
    assert events == [("state", "0", None), ("progress", None, None)]


@pytest.mark.parametrize(
    ("logged", "log"),
    [
        (0, [(LogLines(start=0, lines=["planning", "checking"]), "2")]),
        (1, [(LogLines(start=1, lines=["checking"]), "2")]),
        (2, []),
    ],
    ids=["fresh", "behind", "caught-up"],
)
def test_a_resumed_stream_sends_the_log_from_the_line_it_names(
    logged: int, log: list[tuple[LogLines, str]]
) -> None:
    channels = _channels()
    _ = channels.log.write("planning\nchecking\n")
    _finish(channels)
    events = _stream(channels, FakeControl(), logged=logged)
    sent: list[tuple[LogLines, str | None]] = []
    for event in events:
        match event:
            case ServerSentEvent(data=LogLines() as lines, id=event_id):
                sent.append((lines, event_id))
            case _:
                pass
    assert sent == log


def test_the_progress_event_lists_each_release_s_stage(tmp_path: Path) -> None:
    track = tmp_path / "album" / "01.flac"
    track.parent.mkdir()
    _ = track.write_bytes(b"fLaC")
    release = Release(track.parent, (ScannedFile(track, FileStamp.of(track)),))
    channels = _channels([release])
    _finish(channels)
    progress: list[list[ReleaseProgressView]] = []
    for event in _stream(channels, FakeControl()):
        match event:
            case ServerSentEvent(data=ProgressView() as view):
                progress.append(view.releases)
            case _:
                pass
    assert progress == [
        [
            ReleaseProgressView(
                id=release_key(release.path), stage=ReleaseStage.QUEUED, done=0, total=0
            )
        ]
    ]
