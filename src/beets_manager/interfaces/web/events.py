import asyncio
from collections.abc import AsyncIterable
from typing import TYPE_CHECKING, Protocol

from fastapi.sse import ServerSentEvent

from beets_manager.interfaces.web.models import LogLines, QueueProgress

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from beets_manager.interfaces.web.models import JobProgressView
    from beets_manager.interfaces.web.queue.log import QueueLog
    from beets_manager.interfaces.web.services import ServerControl

SSE_TICK_SECONDS = 0.5
# The events of the queue's stream; FastAPI reads the type at runtime.
QueueEvents = AsyncIterable[ServerSentEvent]


class Progressing(Protocol):
    """What the events read of the queue: its progress and its log."""

    @property
    def log(self) -> QueueLog: ...

    def progress(self) -> tuple[int, list[JobProgressView]]:
        """Return the queue's version, and each job's state and progress."""
        ...


async def queue_events(
    queue: Progressing,
    control: ServerControl,
    logged: int = 0,
    tick: float = SSE_TICK_SECONDS,
) -> AsyncIterator[ServerSentEvent]:
    """Yield the queue's events each ``tick`` seconds until the server stops.

    A state event carries only the queue's version, whose view the page then
    fetches; a progress event carries each job's state and progress, and a log
    event the lines from line ``logged`` on. Each log event's ID is the number of
    lines sent, from which a reconnecting page resumes.
    """
    seen = -1
    while True:
        version, jobs = queue.progress()
        if version != seen:
            seen = version
            yield ServerSentEvent(event="state", raw_data=str(version))
        yield ServerSentEvent(event="progress", data=QueueProgress(jobs=jobs))
        total, lines = queue.log.lines_since(logged)
        if lines:
            log = LogLines(start=logged, lines=lines)
            yield ServerSentEvent(event="log", data=log, id=str(total))
            logged = total
        if control.stopping():
            return
        await asyncio.sleep(tick)
