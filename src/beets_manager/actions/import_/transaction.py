import logging
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, ClassVar, override

from music_manager_runtime.transaction import Phase, PhaseKind, Phases, Transaction

from beets_manager.actions.import_.images import ImagesPhase
from beets_manager.actions.import_.journal.events import (
    Begin,
    Committed,
    ImageRenamed,
    Snapshot,
    StripReplaced,
    StripStarted,
)
from beets_manager.actions.import_.leftovers import LeftoversPhase
from beets_manager.actions.import_.measurements import MeasurementsPhase
from beets_manager.actions.import_.overrides import OverridesPhase
from beets_manager.actions.import_.phase import (
    AlbumRun,
    AlbumState,
    SkippedImportError,
    not_as_planned,
    walk_files,
)
from beets_manager.actions.import_.replacement import ReplacePhase
from beets_manager.actions.import_.strip import Kept, StripFailure, Stripped
from beets_manager.common.files import file_extension
from beets_manager.core.checks.checks import FLAC_EXTENSION
from beets_manager.core.library.backend import (
    AlbumAdded,
    AlbumImported,
    ImportRequest,
    ItemCopied,
    ItemWritten,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

    from music_manager_runtime.journal import JournalStore
    from music_manager_runtime.metrics import MetricsRecorder

    from beets_manager.actions.import_.journal.events import JournalEvent
    from beets_manager.actions.import_.journal.journal import AlbumJournal
    from beets_manager.actions.import_.phase import AlbumServices
    from beets_manager.actions.import_.strip import FlacStripper
    from beets_manager.core.albums.album import AlbumImport, Replacement
    from beets_manager.core.library.backend import (
        AlbumImporter,
        FieldValue,
        ImportEvent,
    )
    from beets_manager.core.library.records import AlbumRecord

log = logging.getLogger(__name__)

# How the notice of a file whose stripped copy was discarded names the difference.
STRIP_FAILURES: Mapping[StripFailure, str] = MappingProxyType(
    {
        StripFailure.STREAMINFO: "the copy has another STREAMINFO block",
        StripFailure.AUDIO: "the copy decodes to other audio",
        StripFailure.FLAC_TEST: "flac -t reports an error in the copy",
    }
)


class BeginPhase(Phase[AlbumRun, AlbumState]):
    name: ClassVar[str] = "begin"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, unit: AlbumRun) -> None:
        album = unit.planned
        unit.state.journal.append(
            Begin(
                plan_id=album.import_id,
                release_id=album.release_id,
                folder=album.folder,
                manifest=album.manifest,
                replacement=unit.replacement,
                overrides=album.overrides,
            )
        )

    @override
    def recover(self, state: AlbumState) -> None:
        pass


class SnapshotPhase(Phase[AlbumRun, AlbumState]):
    """Records the download folder, so that rollback deletes what the import added.

    beets, for one, copies a file without an extension to one with it, in place.
    """

    name: ClassVar[str] = "snapshot"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, unit: AlbumRun) -> None:
        files = tuple(walk_files(unit.planned.folder))
        unit.state.journal.append(Snapshot(files=files))

    @override
    def recover(self, state: AlbumState) -> None:
        # An image renamed before the snapshot may have its old name back already.
        renamed = {rename.source for rename in state.journal.of_kind(ImageRenamed)}
        for snapshot in state.journal.of_kind(Snapshot):
            kept = {*snapshot.files, *renamed}
            for path in walk_files(state.folder):
                if path not in kept:
                    log.info("rollback: deleting %s, which beets added", path)
                    path.unlink()


class ImportPhase(Phase[AlbumRun, AlbumState]):
    """Adds the album to the library and copies, tags, and illustrates its files.

    The backend does all of it in one run, so the journal records each event. Each
    FLAC file loses the tags outside its FLAC stream once it is copied, before
    its tags are written.
    """

    name: ClassVar[str] = "import"
    kind: ClassVar[PhaseKind] = "compensable"

    @override
    def run(self, unit: AlbumRun) -> None:
        journal = unit.state.journal
        replacement = unit.replacement
        request = ImportRequest(
            folder=unit.planned.folder,
            release_id=unit.planned.release_id,
            fields=unit.fields,
            replacing=None if replacement is None else replacement.album_id,
        )
        skipped = unit.importer.import_album(
            request, lambda event: _observe(unit, event)
        )
        imported = journal.of_kind(AlbumImported)
        if not imported and skipped is not None:
            raise SkippedImportError(unit.planned.folder, skipped)
        if not imported:
            raise not_as_planned(unit.planned, "not imported")
        unit.album = unit.state.services.library.album(imported[-1].album_id)

    @override
    def recover(self, state: AlbumState) -> None:
        journal = state.journal
        library_dir = state.services.library.directory
        for started in journal.of_kind(StripStarted):
            if started.temporary.is_file():
                log.info("rollback: deleting %s", started.temporary)
                started.temporary.unlink()
        copied = [event.destination for event in journal.of_kind(ItemCopied)]
        for added in journal.of_kind(AlbumAdded):
            # Each of these paths had no file before the import; an art file that
            # beets replaced is in none of them, so it stays.
            created = [*added.planned_destinations, *added.planned_art, *copied]
            for path in created:
                if path.is_file():
                    log.info("rollback: deleting %s", path)
                    path.unlink()
            _remove_created(added.created_dirs, library_dir)
            self._remove_rows(state, added)

    @staticmethod
    def _remove_rows(album: AlbumState, added: AlbumAdded) -> None:
        library = album.services.library
        record = library.album(added.album_id)
        if record is None:
            return
        allowed = {*added.planned_destinations, *added.sources}
        items = library.album_items(added.album_id)
        if (
            album.begin.release_id in record.release_ids
            and {item.id for item in items} <= set(added.item_ids)
            and all(item.path in allowed for item in items)
        ):
            library.remove_album(added.album_id)
            return
        journal = album.journal.path
        album.services.notify(
            f"left album {added.album_id} in the library; it differs from {journal}"
        )


class CommitPhase(Phase[AlbumRun, AlbumState]):
    name: ClassVar[str] = "commit"
    kind: ClassVar[PhaseKind] = "commit"

    @override
    def run(self, unit: AlbumRun) -> None:
        record = unit.album
        if record is None:
            raise not_as_planned(unit.planned, "not imported")
        if problem := self._difference(unit, record):
            raise not_as_planned(unit.planned, problem)
        unit.state.journal.append(Committed(album_id=record.id))

    @override
    def recover(self, state: AlbumState) -> None:
        pass

    @staticmethod
    def _difference(unit: AlbumRun, record: AlbumRecord) -> str | None:
        library = unit.state.services.library
        items = library.album_items(record.id)
        written = {event.item_id for event in unit.state.journal.of_kind(ItemWritten)}
        checks: Sequence[tuple[bool, str]] = (
            (
                unit.planned.release_id in record.release_ids,
                f"release {', '.join(sorted(record.release_ids)) or 'without an ID'}",
            ),
            (
                record.path is not None
                and record.path.is_relative_to(library.directory),
                f"{record.path}",
            ),
            (
                len(items) == unit.planned.tracks,
                f"{len(items)} of {unit.planned.tracks} tracks",
            ),
            (all(item.id in written for item in items), "tags not written"),
        )
        return next((problem for passed, problem in checks if not passed), None)


class DonePhase(Phase[AlbumRun, AlbumState]):
    name: ClassVar[str] = "done"
    kind: ClassVar[PhaseKind] = "roll_forward"

    @override
    def run(self, unit: AlbumRun) -> None:
        self.recover(unit.state)

    @override
    def recover(self, state: AlbumState) -> None:
        state.services.forget(state.folder)


PHASES = Phases[AlbumRun, AlbumState](
    (
        BeginPhase(),
        ImagesPhase(),
        SnapshotPhase(),
        ImportPhase(),
        CommitPhase(),
        MeasurementsPhase(),
        ReplacePhase(),
        OverridesPhase(),
        LeftoversPhase(),
        DonePhase(),
    ),
    Committed,
)


def _nothing() -> None:
    pass


def _state_of(album: AlbumRun) -> AlbumState:
    return album.state


@dataclass(frozen=True, slots=True)
class AlbumTransaction:
    """Imports one album so that a crash or a signal leaves it whole or absent."""

    services: AlbumServices
    journals: JournalStore[JournalEvent]
    importer: AlbumImporter
    stripper: FlacStripper
    abort_checkpoint: Callable[[], None]
    metrics: MetricsRecorder
    fault: Callable[[], None] = _nothing
    phases: Phases[AlbumRun, AlbumState] = PHASES

    def run(
        self,
        album: AlbumImport,
        fields: Mapping[str, FieldValue],
        replacement: Replacement | None = None,
    ) -> AlbumRecord:
        transaction = Transaction(
            journals=self.journals,
            phases=self.phases,
            state_of=_state_of,
            abort_checkpoint=self.abort_checkpoint,
            notify=self.services.notify,
            spans=self.metrics,
            fault=self.fault,
        )

        def start(journal: AlbumJournal) -> AlbumRun:
            state = AlbumState(self.services, journal)
            return AlbumRun(
                state, album, self.importer, self.stripper, fields, replacement
            )

        run = transaction.run(album.import_id, str(album.folder), start)
        # A replacement moves the album after the import phase read its record.
        record = (
            None if run.album is None else self.services.library.album(run.album.id)
        )
        if record is None:
            raise not_as_planned(album, "not imported")
        return record


def _observe(unit: AlbumRun, event: ImportEvent) -> None:
    journal = unit.state.journal
    # beets commits a transaction even when its body raises, so no signal may stop
    # the album_added record that is written inside one.
    journal.append(event, checkpoint=not isinstance(event, AlbumAdded))
    if (
        isinstance(event, ItemCopied)
        and file_extension(event.destination) == FLAC_EXTENSION
    ):
        _strip(unit, event)


def _strip(unit: AlbumRun, copied: ItemCopied) -> None:
    journal = unit.state.journal
    services = unit.state.services
    path = copied.destination

    def starting(temporary: Path) -> None:
        journal.append(StripStarted(item_id=copied.item_id, temporary=temporary))

    match unit.stripper.strip(path, starting):
        case Stripped(removed=removed):
            journal.append(StripReplaced(item_id=copied.item_id))
            services.detail(f"removed {', '.join(removed)} from {path}")
        case Kept(removed=removed, reason=reason):
            failure = STRIP_FAILURES[reason]
            services.notify(f"kept {', '.join(removed)} in {path}: {failure}")
        case None:
            pass


def _remove_created(directories: Iterable[Path], library_dir: Path) -> None:
    # A folder that the import created holds only what the import put there.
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
