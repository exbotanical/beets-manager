import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from rich.filesize import decimal
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from rich.console import Console


class ProgressSink(Protocol):
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None: ...

    def started(self, path: Path) -> None: ...

    def advanced(self, path: Path, size: int) -> None: ...

    def end(self) -> None: ...


@dataclass(frozen=True, slots=True)
class ProgressSnapshot:
    phase: str
    unit: str
    files_done: int
    files_total: int
    bytes_done: int
    bytes_total: int
    oldest: Path | None
    oldest_age_seconds: float


class ProgressState:
    """Counters and in-flight files, shared by workers and the reporting thread."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock: Callable[[], float] = clock
        self._lock: threading.Lock = threading.Lock()
        self._phase: str = ""
        self._unit: str = "files"
        self._files_total: int = 0
        self._bytes_total: int = 0
        self._files_done: int = 0
        self._bytes_done: int = 0
        self._in_flight: dict[Path, float] = {}

    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        with self._lock:
            self._phase = phase
            self._unit = unit
            self._files_total = files
            self._bytes_total = total_bytes
            self._files_done = 0
            self._bytes_done = 0
            self._in_flight.clear()

    def started(self, path: Path) -> None:
        with self._lock:
            self._in_flight[path] = self._clock()

    def advanced(self, path: Path, size: int) -> None:
        with self._lock:
            _ = self._in_flight.pop(path, None)
            self._files_done += 1
            self._bytes_done += size

    def end(self) -> None:
        with self._lock:
            self._in_flight.clear()

    def snapshot(self) -> ProgressSnapshot:
        with self._lock:
            oldest = min(
                self._in_flight.items(), key=lambda item: item[1], default=None
            )
            return ProgressSnapshot(
                phase=self._phase,
                unit=self._unit,
                files_done=self._files_done,
                files_total=self._files_total,
                bytes_done=self._bytes_done,
                bytes_total=self._bytes_total,
                oldest=oldest[0] if oldest else None,
                oldest_age_seconds=self._clock() - oldest[1] if oldest else 0,
            )


def render_heartbeat(snapshot: ProgressSnapshot, prefix: str) -> str:
    line = (
        f"{prefix}: {snapshot.phase} {snapshot.files_done} of {snapshot.files_total}"
        f" {snapshot.unit}, {decimal(snapshot.bytes_done)} of"
        f" {decimal(snapshot.bytes_total)}"
    )
    if snapshot.oldest is None:
        return line
    age = f"{snapshot.oldest_age_seconds:.0f} s"
    return f"{line}; oldest in progress: {snapshot.oldest} ({age})"


class HeartbeatProgress:
    """Emits one counter line every ``interval`` seconds."""

    def __init__(
        self,
        emit: Callable[[str], None],
        interval: float,
        *,
        prefix: str,
        verbose: bool,
        state: ProgressState | None = None,
    ) -> None:
        self._emit: Callable[[str], None] = emit
        self._interval: float = interval
        self._prefix: str = prefix
        self._verbose: bool = verbose
        self._state: ProgressState = state or ProgressState()
        self._stop: threading.Event = threading.Event()
        self._thread: threading.Thread | None = None

    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        self._state.begin(phase, files, total_bytes, unit)
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._beat, name="heartbeat", daemon=True
        )
        self._thread.start()

    def started(self, path: Path) -> None:
        self._state.started(path)

    def advanced(self, path: Path, size: int) -> None:
        self._state.advanced(path, size)
        if self._verbose:
            self._emit(f"{self._prefix}: done {path}")

    def end(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def beat(self) -> None:
        self._emit(render_heartbeat(self._state.snapshot(), self._prefix))

    def _beat(self) -> None:
        while not self._stop.wait(self._interval):
            self.beat()


class RichProgress:
    """Shows bytes and files done, rate, elapsed time, ETA, and each worker's file."""

    def __init__(self, console: Console, *, prefix: str, verbose: bool) -> None:
        self._prefix: str = prefix
        self._verbose: bool = verbose
        self._progress: Progress = Progress(
            TextColumn("{task.description}"),
            BarColumn(),
            TextColumn("{task.fields[files]}"),
            DownloadColumn(),
            TransferSpeedColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=console,
            transient=True,
        )
        self._lock: threading.Lock = threading.Lock()
        self._overall: TaskID | None = None
        self._workers: dict[int, TaskID] = {}
        self._files_total: int = 0
        self._files_done: int = 0
        self._unit: str = "files"

    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        self._files_total = files
        self._files_done = 0
        self._unit = unit
        self._workers.clear()
        self._overall = self._progress.add_task(
            phase, total=total_bytes, files=self._files_label()
        )
        self._progress.start()

    def started(self, path: Path) -> None:
        worker = threading.get_ident()
        with self._lock:
            task = self._workers.get(worker)
            if task is None:
                task = self._progress.add_task("", total=None, files="", start=False)
                self._workers[worker] = task
        self._progress.update(task, description=f"  {path.name}")

    def advanced(self, path: Path, size: int) -> None:
        self._files_done += 1
        if self._overall is not None:
            self._progress.update(
                self._overall, advance=size, files=self._files_label()
            )
        if self._verbose:
            line = f"{self._prefix}: done {path}"
            self._progress.console.print(line, highlight=False)

    def end(self) -> None:
        self._progress.stop()
        for task in self._progress.task_ids:
            self._progress.remove_task(task)
        self._overall = None

    def _files_label(self) -> str:
        return f"{self._files_done}/{self._files_total} {self._unit}"
