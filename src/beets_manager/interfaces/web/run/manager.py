import queue
import signal
import threading
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING

from music_manager_runtime.signals import ShutdownController

from beets_manager.adapters.beets.paths import default_path_segments
from beets_manager.common.dirs import APP_NAME
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import ACTIVE_PHASES, Phase, RunView
from beets_manager.interfaces.web.run.log import RunLog
from beets_manager.interfaces.web.run.progress import PerReleaseProgress
from beets_manager.interfaces.web.run.state import RunState, Wake
from beets_manager.interfaces.web.run.views import pending_view
from beets_manager.interfaces.web.run.worker import RunChannels, RunWorker

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.core.config.model import Settings
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.run.io import RunDependencies
    from beets_manager.interfaces.web.run.state import Command

RUN_ACTIVE = "a run is in progress; finish or cancel it first"


class RunActiveError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Run:
    """One import in the web app, planned and applied on its own thread."""

    channels: RunChannels
    thread: threading.Thread

    @property
    def id(self) -> str:
        return self.channels.id

    @property
    def state(self) -> RunState:
        return self.channels.state

    @property
    def phase(self) -> Phase:
        return self.state.snapshot()[1].phase

    def send(self, command: Command) -> None:
        self.channels.commands.put(command)


class RunManager:
    """Runs one import at a time; a start while one is active is refused."""

    def __init__(self) -> None:
        self._lock: threading.Lock = threading.Lock()
        self._run: Run | None = None

    def start(
        self,
        releases: Sequence[Release],
        settings: Settings,
        dependencies: RunDependencies,
    ) -> Run:
        with self._lock:
            if self._run is not None and self._run.phase in ACTIVE_PHASES:
                raise RunActiveError(RUN_ACTIVE)
            run = _new_run(releases, settings, dependencies)
            self._run = run
        run.thread.start()
        return run

    def current(self) -> Run | None:
        with self._lock:
            return self._run

    def stop(self) -> None:
        """Have the active run drain on the first call and abort on the second."""
        run = self.current()
        if run is not None:
            run.channels.shutdown.receive(signal.SIGINT)
            run.send(Wake())

    def close(self) -> None:
        """Stop the active run as SIGTERM stops an import, and wait for its thread."""
        run = self.current()
        if run is None:
            return
        if run.phase in ACTIVE_PHASES:
            run.channels.shutdown.receive(signal.SIGTERM)
            run.send(Wake())
        if run.thread.is_alive():
            run.thread.join()


def _new_run(
    releases: Sequence[Release], settings: Settings, dependencies: RunDependencies
) -> Run:
    run_id = uuid.uuid4().hex
    log = RunLog()
    template = default_path_segments()
    pending = [pending_view(release, template) for release in releases]

    def notify(notice: str) -> None:
        _ = log.write(f"{APP_NAME}: {notice}\n")

    channels = RunChannels(
        id=run_id,
        shutdown=ShutdownController(notify),
        log=log,
        progress=PerReleaseProgress(releases),
        commands=queue.Queue(),
        state=RunState(
            RunView(id=run_id, phase=Phase.PLANNING, releases=pending),
            {release_key(release.path): release for release in releases},
        ),
    )
    worker = RunWorker(dependencies, settings, tuple(releases), channels)
    thread = threading.Thread(target=worker, name=f"run-{run_id}")
    return Run(channels, thread)
