import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Protocol, override

from beets import plugins
from beets.autotag.match import AlbumMatch
from beets.importer import Action, DuplicateAction, ImportSession, ImportTask
from beets.library import Album
from beets.plugins import BeetsPlugin
from beets.util import unique_path
from beetsplug.fetchart import IMAGE_EXTENSIONS

from beets_manager.adapters.beets.records import (
    album_fields,
    assign_fields,
    release_id_text,
)
from beets_manager.adapters.beets.views import config_view
from beets_manager.common.errors import LibraryError
from beets_manager.core.library.backend import (
    AlbumAdded,
    AlbumImported,
    ArtSet,
    DuplicateInLibrary,
    ItemCopied,
    ItemWritten,
    LibraryAlbum,
    NoPlannedCandidate,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from beets.autotag.match import TrackMatch
    from beets.importer import SingletonImportTask
    from beets.library import AlbumOrItem, Item, Library

    from beets_manager.adapters.beets.views import OverlayValue
    from beets_manager.core.library.backend import (
        FieldValue,
        ImportEvent,
        ImportRequest,
        ImportSkip,
    )

RELAY_NAME = "beets_manager"

# Copy mode, so that the download folder stays as it was until the album is
# committed; no state file, no remux that deletes the source WAV; one thread, so
# that every event arrives in the thread that journals it; no lastgenre import
# stage, which would replace the genres that the sheet sets.
IMPORT_OVERLAY: Mapping[str, OverlayValue] = MappingProxyType(
    {
        "import.copy": True,
        "import.move": False,
        "import.link": False,
        "import.hardlink": False,
        "import.reflink": False,
        "import.delete": False,
        "import.write": True,
        "import.resume": False,
        "import.incremental": False,
        "import.autotag": True,
        "import.singletons": False,
        "import.group_albums": False,
        "import.pretend": False,
        "import.from_scratch": False,
        "import.remux_mp3_in_wav": False,
        "threaded": False,
        "lastgenre.auto": False,
    }
)


class Row(Protocol):
    """A library row as a listener reads it.

    beets inspects each listener's signature at run time, so its annotations name
    only what exists at run time.
    """

    id: int | None


class ArtRow(Row, Protocol):
    artpath: bytes | None


@dataclass(frozen=True, slots=True)
class AlbumObserver:
    """The album being imported: the fields it gets and where its events go."""

    fields: Mapping[str, FieldValue]
    observe: Callable[[ImportEvent], None]
    library_dir: Path


class ManagedImportTask(ImportTask):
    """An album task whose rows get the planned fields and are journaled at once.

    The album gets only the planned fields that are no fields of items alone. beets
    commits a transaction even when its body raises, so the rows are removed again
    inside the same transaction when anything fails before the journal record.
    """

    def __init__(self, task: ImportTask, album: AlbumObserver) -> None:
        super().__init__(task.toppath, task.paths, task.items)
        self._observer: AlbumObserver = album

    @override
    def add(self, lib: Library) -> None:
        with lib.transaction():
            super().add(lib)
            try:
                items = self.imported_items()
                fields = self._observer.fields
                for item in items:
                    assign_fields(item, fields)
                assign_fields(self.album, album_fields(fields))
                for item in items:
                    item.store()
                self.album.store()
                self._observer.observe(self._added(items))
            except BaseException:
                self.album.remove(delete=False, with_items=True)
                raise

    def _added(self, items: Sequence[Item]) -> AlbumAdded:
        destinations = [_path(unique_path(item.destination())) for item in items]
        album_dir = destinations[0].parent if destinations else None
        planned_art = (
            ()
            if album_dir is None
            else tuple(
                path
                for extension in IMAGE_EXTENSIONS
                if not (
                    path := _path(
                        self.album.art_destination(
                            os.fsencode(f"cover{extension}"), os.fsencode(album_dir)
                        )
                    )
                ).exists()
            )
        )
        return AlbumAdded(
            album_id=_identity(self.album),
            item_ids=tuple(_identity(item) for item in items),
            sources=tuple(_path(item.path) for item in items),
            planned_destinations=tuple(destinations),
            planned_art=planned_art,
            created_dirs=_absent_dirs(destinations, self._observer.library_dir),
        )


class PlannedImportSession(ImportSession):
    """Imports one folder as its plan says, asking nothing.

    It accepts only the planned release and keeps a duplicate only when it is the
    album the plan replaces; any other album is skipped.
    """

    def __init__(
        self, lib: Library, folder: Path, release_id: str, keep: frozenset[int]
    ) -> None:
        super().__init__(lib, None, [os.fsencode(folder)])
        self._release_id: str = release_id
        self._keep: frozenset[int] = keep
        self.skipped: ImportSkip | None = None

    @override
    def should_resume(self, path: bytes) -> bool:
        return False

    @override
    def choose_match(self, task: ImportTask) -> AlbumMatch | Action:
        matches = [m for m in task.candidates or () if isinstance(m, AlbumMatch)]
        offered = tuple(release_id_text(match.info.album_id) for match in matches)
        for match, release_id in zip(matches, offered, strict=True):
            if release_id == self._release_id:
                return match
        self.skipped = NoPlannedCandidate(self._release_id, offered)
        return Action.SKIP

    @override
    def choose_item(self, task: SingletonImportTask) -> TrackMatch | Action:
        return Action.SKIP

    @override
    def get_duplicate_action(
        self, task: ImportTask, found_duplicates: list[AlbumOrItem]
    ) -> DuplicateAction:
        others = [d for d in found_duplicates if d.id not in self._keep]
        if not others:
            return DuplicateAction.KEEP
        self.skipped = DuplicateInLibrary(tuple(_library_album(d) for d in others))
        return DuplicateAction.SKIP


class ImportEventRelay(BeetsPlugin):
    """Passes beets' import events to the album being imported.

    It joins beets' event system through ``register_listener`` alone, so it is not
    a configured plugin; beets keeps listeners per class, so one instance serves
    the whole process.
    """

    def __init__(self) -> None:
        super().__init__(RELAY_NAME)
        self.album: AlbumObserver | None = None
        self.register_listener("import_task_created", self._task_created)
        self.register_listener("item_copied", self._item_copied)
        self.register_listener("after_write", self._after_write)
        self.register_listener("art_set", self._art_set)
        self.register_listener("album_imported", self._album_imported)

    def _task_created(
        self, session: ImportSession, task: ImportTask
    ) -> list[ImportTask] | None:
        del session
        # Sentinel and singleton tasks carry no album.
        if self.album is None or type(task) is not ImportTask:
            return None
        return [ManagedImportTask(task, self.album)]

    def _item_copied(self, item: Row, source: bytes, destination: bytes) -> None:
        del source
        self._forward(
            ItemCopied(item_id=_identity(item), destination=_path(destination))
        )

    def _after_write(self, item: Row, path: bytes) -> None:
        del path
        self._forward(ItemWritten(item_id=_identity(item)))

    def _art_set(self, album: ArtRow) -> None:
        if album.artpath is not None:
            self._forward(ArtSet(path=_path(album.artpath)))

    def _album_imported(self, lib: object, album: Row) -> None:
        del lib
        self._forward(AlbumImported(album_id=_identity(album)))

    def _forward(self, event: ImportEvent) -> None:
        if self.album is not None:
            self.album.observe(event)


@cache
def event_relay() -> ImportEventRelay:
    return ImportEventRelay()


class BeetsAlbumImporter:
    """An ``AlbumImporter`` that runs beets' importer on one folder at a time."""

    def __init__(self, library: Library) -> None:
        self._library: Library = library

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> ImportSkip | None:
        relay = event_relay()
        config_view(("import", "search_ids")).set([request.release_id])
        library_dir = self._library.directory
        relay.album = AlbumObserver(request.fields, observe, library_dir)
        keep = frozenset(() if request.replacing is None else (request.replacing,))
        session = PlannedImportSession(
            self._library, request.folder, request.release_id, keep
        )
        try:
            session.run()
            # beet sends this after its import command; a program of its own must.
            _ = plugins.send(
                "import", lib=self._library, paths=[os.fsencode(request.folder)]
            )
        finally:
            relay.album = None
        return session.skipped


def _library_album(duplicate: AlbumOrItem) -> LibraryAlbum:
    """Return a duplicate as a library album; an item names its artist and title."""
    if isinstance(duplicate, Album):
        names = (duplicate.albumartist, duplicate.album)
    else:
        names = (duplicate.artist, duplicate.title)
    return LibraryAlbum(_identity(duplicate), *names, year=duplicate.year)


def _identity(model: Row) -> int:
    if model.id is None:
        message = "beets reported a row without an id"
        raise LibraryError(message)
    return model.id


def _path(value: bytes) -> Path:
    return Path(os.fsdecode(value))


def _absent_dirs(destinations: Sequence[Path], library_dir: Path) -> tuple[Path, ...]:
    # The folders that copying the files will create, below the library folder.
    absent: dict[Path, None] = {}
    for destination in destinations:
        folder = destination.parent
        while folder != library_dir and folder.is_relative_to(library_dir):
            if folder.exists():
                break
            absent[folder] = None
            folder = folder.parent
    return tuple(absent)
