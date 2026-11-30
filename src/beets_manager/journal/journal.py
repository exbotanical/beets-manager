import logging
import os
import time
from typing import TYPE_CHECKING, Self

from music_manager_runtime.fs import fsync_directory
from pydantic import TypeAdapter, ValidationError

from beets_manager.errors import JournalError
from beets_manager.journal.events import Begin, Committed, JournalEvent

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.metrics import MetricsRecorder

log = logging.getLogger(__name__)

SUFFIX = ".jsonl"
FSYNC_SPAN = "journal_fsync"
_EVENT = TypeAdapter[JournalEvent](JournalEvent)


def _no_checkpoint() -> None:
    pass


class AlbumJournal:
    """One album's write-ahead log: one JSON record per line, each fsynced.

    ``checkpoint`` runs before each record is written and before the journal is
    deleted, so that a signal or an injected fault stops between two records.
    """

    def __init__(
        self,
        path: Path,
        events: list[JournalEvent],
        checkpoint: Callable[[], None] = _no_checkpoint,
        metrics: MetricsRecorder | None = None,
    ) -> None:
        self.path: Path = path
        self._events: list[JournalEvent] = events
        self._checkpoint: Callable[[], None] = checkpoint
        self._metrics: MetricsRecorder | None = metrics

    @classmethod
    def load(
        cls,
        path: Path,
        checkpoint: Callable[[], None] = _no_checkpoint,
        metrics: MetricsRecorder | None = None,
    ) -> Self:
        lines = path.read_bytes().split(b"\n")
        events: list[JournalEvent] = []
        for number, line in enumerate(lines, start=1):
            try:
                events.append(_EVENT.validate_json(line))
            except ValidationError:
                # A crash can tear only the record that was being written, the last.
                if number < len(lines) - 1:
                    message = f"{path}: record {number} cannot be read"
                    raise JournalError(message) from None
        return cls(path, events, checkpoint, metrics)

    @property
    def events(self) -> tuple[JournalEvent, ...]:
        return tuple(self._events)

    @property
    def begin(self) -> Begin | None:
        first = self._events[0] if self._events else None
        return first if isinstance(first, Begin) else None

    @property
    def committed(self) -> bool:
        return any(isinstance(event, Committed) for event in self._events)

    def of_kind[E](self, kind: type[E]) -> list[E]:
        return [event for event in self._events if isinstance(event, kind)]

    def append(self, event: JournalEvent, *, checkpoint: bool = True) -> None:
        if checkpoint:
            self._checkpoint()
        created = not self.path.exists()
        started_ns = time.perf_counter_ns()
        with self.path.open("ab") as handle:
            _ = handle.write(_EVENT.dump_json(event) + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        if created:
            fsync_directory(self.path.parent)
        if self._metrics is not None:
            self._metrics.record_span(FSYNC_SPAN, time.perf_counter_ns() - started_ns)
        self._events.append(event)
        log.info("journal %s: %s", self.path.name, event.kind)

    def delete(self) -> None:
        self._checkpoint()
        self.path.unlink(missing_ok=True)
        fsync_directory(self.path.parent)
        log.info("journal %s: deleted", self.path.name)


class JournalStore:
    """The journals of albums whose import has begun and not yet settled."""

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    def create(
        self,
        plan_id: str,
        checkpoint: Callable[[], None] = _no_checkpoint,
        metrics: MetricsRecorder | None = None,
    ) -> AlbumJournal:
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / f"{plan_id}{SUFFIX}"
        if path.exists():
            message = f"a journal for plan {plan_id} exists already: {path}"
            raise JournalError(message)
        return AlbumJournal(path, [], checkpoint, metrics)

    def pending(self) -> list[Path]:
        if not self.directory.is_dir():
            return []
        return sorted(self.directory.glob(f"*{SUFFIX}"))
