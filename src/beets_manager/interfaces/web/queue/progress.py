import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from music_manager_runtime.progress import ProgressState

from beets_manager.actions.import_.apply import AlbumStage
from beets_manager.core.checks.engine import CHECKING, HASHING, SCANNING
from beets_manager.core.plan.components.lookups import LOOKING_UP
from beets_manager.interfaces.web.models import ENDED_STATES, JobState

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path, PurePath

# The state of each phase of a job's planning.
PHASE_STATES = {
    HASHING: JobState.HASHING,
    CHECKING: JobState.CHECKING,
    SCANNING: JobState.SCANNING,
    LOOKING_UP: JobState.LOOKING_UP,
}
COUNTED_STATES = frozenset(
    {JobState.HASHING, JobState.CHECKING, JobState.SCANNING, JobState.IMPORTING}
)


@dataclass(frozen=True, slots=True)
class JobStage:
    state: JobState
    done: int
    total: int


class JobProgress(ProgressState):
    """A job's progress, as ``ProgressState`` counts it, and the job's state.

    A check phase counts the release's files done of the files it begins with; an
    import counts the files written of the album's files. Once the job has ended,
    its state no longer changes; the queue ends it.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        super().__init__(clock)
        self._stage_lock: threading.Lock = threading.Lock()
        self._stage: JobStage = JobStage(JobState.QUEUED, 0, 0)

    @override
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        super().begin(phase, files, total_bytes, unit)
        with self._stage_lock:
            current = self._stage.state
            state = PHASE_STATES.get(phase)
            if state is not None and current not in ENDED_STATES:
                counted = state in COUNTED_STATES
                self._stage = JobStage(state, 0, files if counted else 0)
            elif current is JobState.IMPORTING:
                self._stage = JobStage(current, 0, files)

    @override
    def finished(self, path: PurePath) -> None:
        super().finished(path)
        with self._stage_lock:
            stage = self._stage
            if stage.state in COUNTED_STATES:
                done = min(stage.done + 1, stage.total)
                self._stage = JobStage(stage.state, done, stage.total)

    @override
    def end(self) -> None:
        super().end()
        with self._stage_lock:
            stage = self._stage
            # A scan can count fewer files than it scanned.
            if stage.state is JobState.SCANNING:
                self._stage = JobStage(stage.state, stage.total, stage.total)

    def mark(self, state: JobState) -> bool:
        """Set the job's state; return False, and change nothing, once it ended."""
        with self._stage_lock:
            if self._stage.state in ENDED_STATES:
                return False
            self._stage = JobStage(state, 0, 0)
            return True

    def album(self, folder: Path, stage: AlbumStage) -> None:
        """Count the files of the job's album afresh as its import starts."""
        del folder
        if stage is AlbumStage.IMPORTING:
            with self._stage_lock:
                self._stage = JobStage(JobState.IMPORTING, 0, 0)

    @property
    def stage(self) -> JobStage:
        with self._stage_lock:
            return self._stage
