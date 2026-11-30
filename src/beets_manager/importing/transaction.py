import logging
import os
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Literal, override

from beets_manager.journal.events import Begin, Committed, Snapshot
from beets_manager.library.backend import (
    AlbumAdded,
    AlbumImported,
    ArtSet,
    ImportRequest,
    ItemWritten,
)
from beets_manager.runtime.errors import ImportVerificationError, JournalError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence

    from beets_manager.importing.plan import ImportPlan, PlanStore
    from beets_manager.journal.journal import AlbumJournal, JournalStore
    from beets_manager.library.backend import (
        AlbumImporter,
        FieldValue,
        ImportEvent,
        LibraryBackend,
    )
    from beets_manager.library.records import AlbumRecord
    from beets_manager.runtime.metrics import MetricsRecorder

log = logging.getLogger(__name__)

type PhaseKind = Literal["compensable", "commit", "roll_forward"]


class Outcome(StrEnum):
    ROLLED_BACK = "rolled back"
    COMPLETED = "completed"


@dataclass(frozen=True, slots=True)
class AlbumServices:
    """What every phase uses, both to import an album and to recover one."""

    library: LibraryBackend
    plans: PlanStore
    archive_subfolder: str
    notify: Callable[[str], None]


@dataclass(slots=True)
class AlbumState:
    services: AlbumServices
    journal: AlbumJournal

    @property
    def begin(self) -> Begin:
        begin = self.journal.begin
        if begin is None:
            message = f"{self.journal.path} does not start with a begin record"
            raise JournalError(message)
        return begin

    @property
    def folder(self) -> Path:
        return self.begin.folder


@dataclass(slots=True)
class AlbumRun:
    state: AlbumState
    plan: ImportPlan
    importer: AlbumImporter
    fields: Mapping[str, FieldValue]
    replacing: int | None
    # False once the album is committed or rolling back, both of which run to the end.
    abortable: bool = True
    album: AlbumRecord | None = None


class Phase(ABC):
    """One step of an album import; ``recover`` settles it from the journal alone.

    A compensable phase's ``recover`` undoes it; a roll-forward phase's ``recover``
    finishes it. Each checks the current state first, so it can run again.
    """

    name: ClassVar[str]
    kind: ClassVar[PhaseKind]

    @abstractmethod
    def run(self, album: AlbumRun) -> None: ...

    @abstractmethod
    def recover(self, album: AlbumState) -> None: ...


class BeginPhase(Phase):
    name: ClassVar[str] = "begin"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, album: AlbumRun) -> None:
        plan = album.plan
        album.state.journal.append(
            Begin(
                plan_id=plan.plan_id,
                release_id=plan.release_id,
                folder=plan.folder,
                manifest=plan.manifest,
                replacing=album.replacing,
            )
        )

    @override
    def recover(self, album: AlbumState) -> None:
        pass


class SnapshotPhase(Phase):
    """Records the download folder, so that rollback deletes what the import added.

    beets, for one, copies a file without an extension to one with it, in place.
    """

    name: ClassVar[str] = "snapshot"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, album: AlbumRun) -> None:
        files = tuple(sorted(_files(album.plan.folder)))
        album.state.journal.append(Snapshot(files=files))

    @override
    def recover(self, album: AlbumState) -> None:
        for snapshot in album.journal.of_kind(Snapshot):
            kept = set(snapshot.files)
            for path in _files(album.folder):
                if path not in kept:
                    log.info("rollback: deleting %s, which beets added", path)
                    path.unlink()


class ImportPhase(Phase):
    """Adds the album to the library and copies, tags, and illustrates its files.

    The backend does all of it in one run, so the journal records each event.
    """

    name: ClassVar[str] = "import"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, album: AlbumRun) -> None:
        journal = album.state.journal
        request = ImportRequest(
            folder=album.plan.folder,
            release_id=album.plan.release_id,
            fields=album.fields,
            replacing=album.replacing,
        )
        album.importer.import_album(request, lambda event: _record(journal, event))
        imported = journal.of_kind(AlbumImported)
        if not imported:
            raise _not_as_planned(album.plan, "not imported")
        album.album = album.state.services.library.album(imported[-1].album_id)

    @override
    def recover(self, album: AlbumState) -> None:
        journal = album.journal
        library_dir = album.services.library.directory
        for added in journal.of_kind(AlbumAdded):
            created = [
                *added.planned_destinations,
                *(art.path for art in journal.of_kind(ArtSet)),
            ]
            for path in created:
                if path.is_file():
                    log.info("rollback: deleting %s", path)
                    path.unlink()
            _remove_created(added.created_dirs, library_dir)
            self._remove_rows(album, added)

    @staticmethod
    def _remove_rows(album: AlbumState, added: AlbumAdded) -> None:
        library = album.services.library
        record = library.album(added.album_id)
        if record is None:
            return
        begin = album.begin
        sources = (begin.folder / entry.path for entry in begin.manifest)
        allowed = {*added.planned_destinations, *sources}
        items = library.album_items(added.album_id)
        if (
            record.mb_albumid == album.begin.release_id
            and {item.id for item in items} <= set(added.item_ids)
            and all(item.path in allowed for item in items)
        ):
            library.remove_album(added.album_id)
            return
        journal = album.journal.path
        album.services.notify(
            f"left album {added.album_id} in the library; it differs from {journal}"
        )


class CommitPhase(Phase):
    name: ClassVar[str] = "commit"
    kind: ClassVar[PhaseKind] = "commit"

    @override
    def run(self, album: AlbumRun) -> None:
        record = album.album
        if record is None:
            raise _not_as_planned(album.plan, "not imported")
        if problem := self._difference(album, record):
            raise _not_as_planned(album.plan, problem)
        album.state.journal.append(Committed(album_id=record.id))
        album.abortable = False

    @override
    def recover(self, album: AlbumState) -> None:
        pass

    @staticmethod
    def _difference(album: AlbumRun, record: AlbumRecord) -> str | None:
        services = album.state.services
        archive = services.library.directory / services.archive_subfolder
        items = services.library.album_items(record.id)
        written = {event.item_id for event in album.state.journal.of_kind(ItemWritten)}
        checks: Sequence[tuple[bool, str]] = (
            (
                record.mb_albumid == album.plan.release_id,
                f"release {record.mb_albumid}",
            ),
            (record.archive, "archive is not set"),
            (
                record.path is not None and record.path.is_relative_to(archive),
                f"{record.path}",
            ),
            (
                len(items) == album.plan.tracks,
                f"{len(items)} of {album.plan.tracks} tracks",
            ),
            (all(item.id in written for item in items), "tags not written"),
        )
        return next((problem for passed, problem in checks if not passed), None)


class DonePhase(Phase):
    name: ClassVar[str] = "done"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, album: AlbumRun) -> None:
        self.recover(album.state)

    @override
    def recover(self, album: AlbumState) -> None:
        album.services.plans.remove(album.folder)
        album.journal.delete()


PHASES: tuple[Phase, ...] = (
    BeginPhase(),
    SnapshotPhase(),
    ImportPhase(),
    CommitPhase(),
    DonePhase(),
)


@dataclass(frozen=True, slots=True)
class AlbumTransaction:
    """Imports one album so that a crash or a signal leaves it whole or absent."""

    services: AlbumServices
    journals: JournalStore
    importer: AlbumImporter
    abort_checkpoint: Callable[[], None]
    metrics: MetricsRecorder
    fault: Callable[[], None] = lambda: None
    phases: Sequence[Phase] = PHASES

    def run(
        self,
        plan: ImportPlan,
        fields: Mapping[str, FieldValue],
        replacing: int | None = None,
    ) -> AlbumRecord:
        album: AlbumRun | None = None

        def checkpoint() -> None:
            self.fault()
            if album is None or album.abortable:
                self.abort_checkpoint()

        journal = self.journals.create(plan.plan_id, checkpoint, self.metrics)
        album = AlbumRun(
            AlbumState(self.services, journal), plan, self.importer, fields, replacing
        )
        try:
            self._run(album, self._before_commit())
        except Exception:
            album.abortable = False
            if journal.path.exists():
                self.services.notify(f"rolling back {plan.folder}; wait")
                _ = settle(album.state, self.phases)
            raise
        self._run(album, self._after_commit())
        if album.album is None:
            raise _not_as_planned(plan, "not imported")
        return album.album

    def _before_commit(self) -> list[Phase]:
        return [phase for phase in self.phases if phase.kind != "roll_forward"]

    def _after_commit(self) -> list[Phase]:
        return [phase for phase in self.phases if phase.kind == "roll_forward"]

    def _run(self, album: AlbumRun, phases: Iterable[Phase]) -> None:
        for phase in phases:
            started_ns = time.perf_counter_ns()
            phase.run(album)
            self.metrics.record_span(
                f"phase {phase.name}", time.perf_counter_ns() - started_ns
            )


def settle(album: AlbumState, phases: Sequence[Phase] = PHASES) -> Outcome:
    """Roll an album back from its journal, or complete it once it is committed."""
    if album.journal.committed:
        for phase in phases:
            if phase.kind == "roll_forward":
                phase.recover(album)
        return Outcome.COMPLETED
    for phase in reversed(phases):
        if phase.kind == "compensable":
            phase.recover(album)
    album.journal.delete()
    return Outcome.ROLLED_BACK


def _record(journal: AlbumJournal, event: ImportEvent) -> None:
    # beets commits a transaction even when its body raises, so no signal may stop
    # the album_added record that is written inside one.
    journal.append(event, checkpoint=not isinstance(event, AlbumAdded))


def _not_as_planned(plan: ImportPlan, detail: str) -> ImportVerificationError:
    return ImportVerificationError(
        f"beets did not import {plan.folder} as proposed: {detail}"
    )


def _files(folder: Path) -> Iterable[Path]:
    for parent, _, names in os.walk(folder):
        for name in names:
            yield Path(parent, name)


def _remove_created(directories: Iterable[Path], library_dir: Path) -> None:
    # A folder that the import created holds only what the import put there, such as
    # an album art file that beets copied before it reported art_set.
    inside = [
        d for d in directories if d.is_relative_to(library_dir) and d != library_dir
    ]
    for directory in sorted(inside, key=lambda path: len(path.parts), reverse=True):
        if not directory.is_dir():
            continue
        for entry in directory.iterdir():
            if entry.is_file() or entry.is_symlink():
                log.info("rollback: deleting %s", entry)
                entry.unlink()
        if not any(directory.iterdir()):
            directory.rmdir()
