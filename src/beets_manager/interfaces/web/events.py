import asyncio
from collections.abc import AsyncIterable
from typing import TYPE_CHECKING

from fastapi.sse import ServerSentEvent

from beets_manager.interfaces.web.models import ACTIVE_PHASES, LogLines
from beets_manager.interfaces.web.run.views import progress_view

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from beets_manager.interfaces.web.run.worker import RunChannels
    from beets_manager.interfaces.web.services import ServerControl

SSE_TICK_SECONDS = 0.5
# The events of a run's stream; FastAPI reads the type at runtime.
RunEvents = AsyncIterable[ServerSentEvent]


async def run_events(
    channels: RunChannels,
    control: ServerControl,
    logged: int = 0,
    tick: float = SSE_TICK_SECONDS,
) -> AsyncIterator[ServerSentEvent]:
    """Yield a run's events each ``tick`` seconds until it ends or the server stops.

    A state event carries only the version of the run's view, which the page then
    fetches; a progress event carries the progress, and a log event the lines from
    line ``logged`` on. Each log event's ID is the number of lines sent, from which
    a reconnecting page resumes. Once the run has ended, an end event carries its
    phase, and the page closes the stream.
    """
    seen = -1
    while True:
        version, view = channels.state.snapshot()
        if version != seen:
            seen = version
            yield ServerSentEvent(event="state", raw_data=str(version))
        progress = progress_view(
            channels.progress.snapshot(), channels.progress.releases()
        )
        yield ServerSentEvent(event="progress", data=progress)
        total, lines = channels.log.lines_since(logged)
        if lines:
            log = LogLines(start=logged, lines=lines)
            yield ServerSentEvent(event="log", data=log, id=str(total))
            logged = total
        if view.phase not in ACTIVE_PHASES:
            yield ServerSentEvent(event="end", raw_data=view.phase)
            return
        if control.stopping():
            return
        await asyncio.sleep(tick)
