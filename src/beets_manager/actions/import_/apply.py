import logging
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING

from beets_manager.actions.import_.images import image_renames
from beets_manager.actions.import_.leftovers import Leftovers, plan_leftovers
from beets_manager.actions.import_.phase import walk_files
from beets_manager.actions.import_.questions import Decision, InUse, Skipped
from beets_manager.core.library.backend import ItemCopied, ItemWritten

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from music_manager_runtime.progress import ProgressSink
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.actions.import_.admission import Unchanged
    from beets_manager.actions.import_.journal.events import ImageRenamed
    from beets_manager.actions.import_.phase import FolderRules
    from beets_manager.actions.import_.transaction import AlbumTransaction
    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.core.albums.vocabulary import Vocabulary
    from beets_manager.core.library.backend import (
        AlbumImporter,
        ImportEvent,
        ImportRequest,
        ImportSkip,
        LibraryBackend,
        PlannedFile,
    )

log = logging.getLogger(__name__)


def values_in_use(library: LibraryBackend, vocabulary: Vocabulary) -> InUse:
    albums = library.albums()
    genres = frozenset(genre for album in albums for genre in album.genres)
    return InUse(
        categories=frozenset(album.category for album in albums if album.category),
        genres=genres,
        listed_genres=frozenset(g for g in genres if not vocabulary.denies(g)),
    )


@dataclass(frozen=True, slots=True)
class AlbumChanges:
    """What importing one album changes, as a dry run reports it."""

    decision: Decision
    renames: tuple[ImageRenamed, ...]
    files: tuple[PlannedFile, ...]
    replaced_target: Path | None
    leftovers: Leftovers


def album_changes(
    decision: Decision,
    files: tuple[PlannedFile, ...],
    replaced_target: Path | None,
    rules: FolderRules,
) -> AlbumChanges:
    """Compute the changes from the folder as it is, without changing it."""
    folder = decision.album.folder
    listing = list(walk_files(folder))
    renames = tuple(image_renames(listing, rules))
    renamed = {rename.source: rename.destination for rename in renames}
    original = {rename.destination: rename.source for rename in renames}
    after = [renamed.get(path, path) for path in listing]
    consumed = {planned.source for planned in files}

    # Not yet renamed, an image is read by its present name.
    def renamed_mime_type(path: Path) -> str:
        return rules.mime_type(original.get(path, path))

    renamed_rules = replace(rules, mime_type=renamed_mime_type)
    return AlbumChanges(
        decision=decision,
        renames=renames,
        files=files,
        replaced_target=replaced_target,
        leftovers=plan_leftovers(after, consumed, renamed_rules),
    )


@dataclass(frozen=True, slots=True)
class ProgressImporter:
    """An ``AlbumImporter`` that reports each file copied and tagged to ``progress``.

    Each event reaches the journal first, so a signal stops before it is shown.
    """

    importer: AlbumImporter
    progress: ProgressSink

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> ImportSkip | None:
        copied: dict[int, Path] = {}

        def report(event: ImportEvent) -> None:
            observe(event)
            match event:
                case ItemCopied(item_id=item_id, destination=destination):
                    copied[item_id] = destination
                    self.progress.started(destination)
                case ItemWritten(item_id=item_id) if item_id in copied:
                    path = copied[item_id]
                    self.progress.flushed(path.stat().st_size)
                    self.progress.finished(path)
                case _:
                    pass

        return self.importer.import_album(request, report)


@dataclass(frozen=True, slots=True)
class FailedAlbum:
    folder: Path
    error: Exception


@dataclass(frozen=True, slots=True)
class Vanished:
    """An album whose folder vanished or changed after its questions."""

    folder: Path
    reason: Unchanged


@dataclass(frozen=True, slots=True)
class ApplyReport:
    imported: int
    # The albums that an answer kept out of the import.
    declined: int
    duration_seconds: float
    interrupted: bool
    failed: tuple[FailedAlbum, ...]
    vanished: tuple[Vanished, ...] = ()
    # The library folder of each imported album.
    albums: tuple[Path, ...] = ()
    # The library folder of each album that an imported album replaced.
    replaced: tuple[Path, ...] = ()
    # The release folder of each album whose import completed.
    sources: tuple[Path, ...] = ()


class AlbumStage(StrEnum):
    IMPORTING = "importing"
    IMPORTED = "imported"
    FAILED = "failed"
    VANISHED = "vanished"


type AlbumListener = Callable[[Path, AlbumStage], None]


def ignore_album(folder: Path, stage: AlbumStage) -> None:
    del folder, stage


@dataclass(frozen=True, slots=True)
class ApplyService:
    """Imports each decided album in turn.

    An album that fails is rolled back and reported, and the next album follows.
    ``verify`` returns why an album may no longer be imported, such as its folder
    having vanished since the questions, or None. ``on_album`` hears each album's
    release folder as its import starts and with its outcome.
    """

    transaction: AlbumTransaction
    progress: ProgressSink
    shutdown: ShutdownController
    verify: Callable[[AlbumImport], Unchanged | None]
    on_album: AlbumListener = ignore_album

    def apply(self, decisions: Sequence[Decision | Skipped]) -> ApplyReport:
        started = time.perf_counter()
        chosen = [d for d in decisions if isinstance(d, Decision)]
        importer = ProgressImporter(self.transaction.importer, self.progress)
        transaction = replace(self.transaction, importer=importer)
        imported: list[Path] = []
        replaced: list[Path] = []
        sources: list[Path] = []
        failed: list[FailedAlbum] = []
        vanished: list[Vanished] = []
        for number, decision in enumerate(chosen, start=1):
            if self.shutdown.draining:
                break
            album = decision.album
            if (reason := self.verify(album)) is not None:
                vanished.append(Vanished(album.folder, reason))
                self.on_album(album.folder, AlbumStage.VANISHED)
                continue
            self.on_album(album.folder, AlbumStage.IMPORTING)
            phase = f"album {number}/{len(chosen)}: copying and tagging"
            self.progress.begin(phase, album.tracks, _audio_bytes(album), unit="files")
            try:
                record = transaction.run(album, decision.fields(), album.replacement)
            except Exception as error:
                log.exception("importing %s failed", album.folder)
                failed.append(FailedAlbum(album.folder, error))
                self.on_album(album.folder, AlbumStage.FAILED)
                continue
            finally:
                self.progress.end()
            sources.append(album.folder)
            self.on_album(album.folder, AlbumStage.IMPORTED)
            if record.path is not None:
                imported.append(record.path)
            if album.replacement is not None:
                replaced.append(album.replacement.folder)
        return ApplyReport(
            imported=len(imported),
            declined=sum(isinstance(d, Skipped) for d in decisions),
            duration_seconds=time.perf_counter() - started,
            interrupted=self.shutdown.draining,
            failed=tuple(failed),
            vanished=tuple(vanished),
            albums=tuple(imported),
            replaced=tuple(replaced),
            sources=tuple(sources),
        )


def _audio_bytes(album: AlbumImport) -> int:
    sizes = {album.folder / entry.path: entry.size for entry in album.manifest}
    return sum(sizes.get(planned.source, 0) for planned in album.files)
