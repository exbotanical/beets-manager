import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pytest
from fastapi.sse import ServerSentEvent

from beets_manager.interfaces.web.events import queue_events
from beets_manager.interfaces.web.models import (
    JobProgressView,
    JobState,
    LogLines,
    QueueProgress,
)
from beets_manager.interfaces.web.queue.log import QueueLog
from tests.interfaces.web.harness import FakeControl

if TYPE_CHECKING:
    from collections.abc import Callable

HASHING = JobProgressView(id="a", state=JobState.HASHING, place=None, done=1, total=4)
QUEUED = JobProgressView(id="b", state=JobState.QUEUED, place=1, done=0, total=0)


@dataclass
class FakeQueue:
    version: int = 0
    jobs: list[JobProgressView] = field(default_factory=list[JobProgressView])
    log: QueueLog = field(default_factory=QueueLog)

    def progress(self) -> tuple[int, list[JobProgressView]]:
        return self.version, list(self.jobs)


def _stream(
    queue: FakeQueue,
    control: FakeControl,
    after_first: Callable[[], None] = lambda: None,
    logged: int = 0,
) -> list[ServerSentEvent]:
    async def collect() -> list[ServerSentEvent]:
        events: list[ServerSentEvent] = []
        async for event in queue_events(queue, control, logged, tick=0):
            if not events:
                after_first()
            events.append(event)
        return events

    return asyncio.run(collect())


def test_the_events_announce_each_version_until_the_server_stops() -> None:
    queue = FakeQueue()
    control = FakeControl()
    _ = queue.log.write("cancelled one\n")

    async def collect() -> list[ServerSentEvent]:
        events: list[ServerSentEvent] = []
        async for event in queue_events(queue, control, tick=0):
            events.append(event)
            queue.version = 3
            control.stopped = control.stopped or event.raw_data == "3"
        return events

    events = asyncio.run(collect())
    assert [(event.event, event.raw_data, event.id) for event in events] == [
        ("state", "0", None),
        ("progress", None, None),
        ("log", None, "1"),
        ("state", "3", None),
        ("progress", None, None),
    ]


def test_an_unchanged_version_is_not_announced_again() -> None:
    queue = FakeQueue(version=2)
    control = FakeControl()
    rounds = 0

    def stop_after_two(event: ServerSentEvent) -> None:
        nonlocal rounds
        rounds += event.event == "progress"
        control.stopped = rounds >= 2

    async def collect() -> list[str | None]:
        events: list[str | None] = []
        async for event in queue_events(queue, control, tick=0):
            stop_after_two(event)
            events.append(event.event)
        return events

    assert asyncio.run(collect()) == ["state", "progress", "progress"]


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
    queue = FakeQueue()
    _ = queue.log.write("planning\nchecking\n")
    events = _stream(queue, FakeControl(stopped=True), logged=logged)
    sent: list[tuple[LogLines, str | None]] = []
    for event in events:
        match event:
            case ServerSentEvent(data=LogLines() as lines, id=event_id):
                sent.append((lines, event_id))
            case _:
                pass
    assert sent == log


def test_the_progress_event_lists_each_job_s_state_place_and_files() -> None:
    queue = FakeQueue(jobs=[HASHING, QUEUED])
    progress: list[QueueProgress] = []
    for event in _stream(queue, FakeControl(stopped=True)):
        match event:
            case ServerSentEvent(data=QueueProgress() as sent):
                progress.append(sent)
            case _:
                pass
    assert progress == [QueueProgress(jobs=[HASHING, QUEUED])]
