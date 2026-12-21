import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, override

from music_manager_runtime.progress import ProgressState

from beets_manager.actions.import_.apply import AlbumStage
from beets_manager.core.checks.engine import CHECKING, HASHING, SCANNING
from beets_manager.core.plan.components.lookups import LOOKING_UP
from beets_manager.interfaces.web.labels import release_key
from beets_manager.interfaces.web.models import ReleaseStage

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import PurePath

    from beets_manager.core.releases.release import Release

# The stage of each phase that reports the files of releases.
PHASE_STAGES = {
    HASHING: ReleaseStage.HASHING,
    CHECKING: ReleaseStage.CHECKING,
    SCANNING: ReleaseStage.SCANNING,
    LOOKING_UP: ReleaseStage.LOOKING_UP,
}
CHECK_STAGES = frozenset(
    {ReleaseStage.HASHING, ReleaseStage.CHECKING, ReleaseStage.SCANNING}
)
# The album's import reports each file it copies and tags.
ALBUM_STAGES = {
    AlbumStage.IMPORTING: ReleaseStage.IMPORTING,
    AlbumStage.IMPORTED: ReleaseStage.IMPORTED,
    AlbumStage.FAILED: ReleaseStage.ERROR,
    AlbumStage.VANISHED: ReleaseStage.SKIPPED,
}


@dataclass(frozen=True, slots=True)
class ReleaseProgressSnapshot:
    key: str
    stage: ReleaseStage
    done: int
    total: int


class PerReleaseProgress(ProgressState):
    """A run's progress, as ``ProgressState`` counts it, and each release's stage.

    A check stage counts the release's files done of its files; an import counts
    the files written of the album's files. A path of no release, such as the copy
    of the library, changes no release's row.
    """

    def __init__(
        self, releases: Sequence[Release], clock: Callable[[], float] = time.monotonic
    ) -> None:
        super().__init__(clock)
        self._release_lock: threading.Lock = threading.Lock()
        self._keys: dict[PurePath, str] = {}
        self._files: dict[str, int] = {}
        self._rows: dict[str, ReleaseProgressSnapshot] = {}
        for release in releases:
            key = release_key(release.path)
            self._keys[release.path] = key
            self._keys.update((scanned.path, key) for scanned in release.files)
            self._files[key] = len(release.files)
            self._rows[key] = ReleaseProgressSnapshot(key, ReleaseStage.QUEUED, 0, 0)
        self._stage: ReleaseStage | None = None
        self._importing: str | None = None

    @override
    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        super().begin(phase, files, total_bytes, unit)
        with self._release_lock:
            self._stage = PHASE_STAGES.get(phase)
            importing = self._importing
            if self._stage is None and importing is not None:
                self._stage = ReleaseStage.IMPORTING
                self._rows[importing] = ReleaseProgressSnapshot(
                    importing, ReleaseStage.IMPORTING, 0, files
                )

    @override
    def started(self, path: PurePath) -> None:
        super().started(path)
        with self._release_lock:
            if self._stage is ReleaseStage.LOOKING_UP:
                key = self._keys.get(path)
                if key is not None:
                    self._rows[key] = ReleaseProgressSnapshot(
                        key, ReleaseStage.LOOKING_UP, 0, 0
                    )
            elif self._stage in CHECK_STAGES:
                self._advance(path, counted=False)

    @override
    def finished(self, path: PurePath) -> None:
        super().finished(path)
        with self._release_lock:
            if self._stage in CHECK_STAGES:
                self._advance(path, counted=True)
            elif self._stage is ReleaseStage.IMPORTING and self._importing is not None:
                row = self._rows[self._importing]
                done = min(row.done + 1, row.total)
                self._rows[row.key] = ReleaseProgressSnapshot(
                    row.key, row.stage, done, row.total
                )

    @override
    def end(self) -> None:
        super().end()
        with self._release_lock:
            # A scan can count fewer files than it scanned.
            for key, row in self._rows.items():
                if row.stage is ReleaseStage.SCANNING:
                    self._rows[key] = ReleaseProgressSnapshot(
                        key, row.stage, row.total, row.total
                    )
            self._stage = None

    def mark(self, path: PurePath, stage: ReleaseStage) -> None:
        """Set the stage of the release in the folder ``path``."""
        with self._release_lock:
            key = self._keys.get(path)
            if key is not None:
                self._rows[key] = ReleaseProgressSnapshot(key, stage, 0, 0)

    def album(self, folder: PurePath, stage: AlbumStage) -> None:
        """Set the stage of the release whose album the import reports."""
        with self._release_lock:
            key = self._keys.get(folder)
            if key is None:
                return
            self._importing = key if stage is AlbumStage.IMPORTING else None
            row = self._rows[key]
            self._rows[key] = ReleaseProgressSnapshot(
                key, ALBUM_STAGES[stage], row.done, row.total
            )

    def releases(self) -> list[ReleaseProgressSnapshot]:
        """Return each release's row, in the order of the run's releases."""
        with self._release_lock:
            return list(self._rows.values())

    def _advance(self, path: PurePath, *, counted: bool) -> None:
        stage = self._stage
        key = self._keys.get(path)
        if stage is None or key is None:
            return
        row = self._rows[key]
        if row.stage is not ReleaseStage.QUEUED and row.stage not in CHECK_STAGES:
            return
        if row.stage is not stage:
            row = ReleaseProgressSnapshot(key, stage, 0, self._files[key])
        done = min(row.done + counted, row.total)
        self._rows[key] = ReleaseProgressSnapshot(key, stage, done, row.total)
