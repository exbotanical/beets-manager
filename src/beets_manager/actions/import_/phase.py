import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.errors import JournalError

from beets_manager.actions.import_.journal.events import Committed
from beets_manager.actions.import_.journal.journal import begin_of
from beets_manager.common.errors import ImportVerificationError

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping

    from beets_manager.actions.import_.journal.events import Begin
    from beets_manager.actions.import_.journal.journal import AlbumJournal
    from beets_manager.actions.import_.strip import FlacStripper
    from beets_manager.core.albums.album import AlbumImport, Replacement
    from beets_manager.core.cache.store import MeasurementCache
    from beets_manager.core.library.backend import (
        AlbumImporter,
        FieldValue,
        ImportSkip,
        LibraryBackend,
    )
    from beets_manager.core.library.records import AlbumRecord


@dataclass(frozen=True, slots=True)
class FolderRules:
    """How the download folder's files are told apart."""

    mime_type: Callable[[Path], str]
    # MIME type of each image kept, mapped to the extension it gets.
    image_types: Mapping[str, str]
    audio_extensions: frozenset[str]


@dataclass(frozen=True, slots=True)
class AlbumServices:
    """What every phase uses, both to import an album and to recover one."""

    library: LibraryBackend
    # Removes the cached plan of the release in a folder, once it is imported.
    forget: Callable[[Path], None]
    folders: FolderRules
    # This run's folder in paths.replaced, where each replaced album's folder goes.
    replaced: Path
    measurements: MeasurementCache
    # Notices go to stderr; results, such as the files moved, to stdout.
    notify: Callable[[str], None]
    emit: Callable[[str], None]
    # Results printed only with --verbose, such as each file deleted.
    detail: Callable[[str], None]


@dataclass(slots=True)
class AlbumState:
    services: AlbumServices
    journal: AlbumJournal

    @property
    def begin(self) -> Begin:
        begin = begin_of(self.journal)
        if begin is None:
            message = f"{self.journal.path} does not start with a begin record"
            raise JournalError(message)
        return begin

    @property
    def folder(self) -> Path:
        return self.begin.folder

    @property
    def album_id(self) -> int:
        committed = self.journal.of_kind(Committed)
        if not committed:
            message = f"{self.journal.path} has no commit record"
            raise JournalError(message)
        return committed[-1].album_id


@dataclass(slots=True)
class AlbumRun:
    state: AlbumState
    planned: AlbumImport
    importer: AlbumImporter
    stripper: FlacStripper
    fields: Mapping[str, FieldValue]
    replacement: Replacement | None
    album: AlbumRecord | None = None


class SkippedImportError(ImportVerificationError):
    """beets skipped the import of ``folder``; ``skip`` says why."""

    def __init__(self, folder: Path, skip: ImportSkip) -> None:
        super().__init__(f"beets skipped the import of {folder}")
        self.folder: Path = folder
        self.skip: ImportSkip = skip


def not_as_planned(album: AlbumImport, detail: str) -> ImportVerificationError:
    return ImportVerificationError(
        f"beets did not import {album.folder} as planned: {detail}"
    )


def walk_files(folder: Path) -> Iterator[Path]:
    """Yield every file under ``folder``, in a stable order."""
    for parent, directories, names in os.walk(folder):
        directories.sort()
        for name in sorted(names):
            yield Path(parent, name)
