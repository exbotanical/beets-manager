import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from beets.library import Item, Library
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.metrics import MetricsRecorder
from music_manager_runtime.scan import ScannedFile
from music_manager_runtime.testing import RecordedRunner

from beets_manager.actions.import_.journal.journal import album_journals
from beets_manager.actions.import_.journal.recovery import AlbumRecovery
from beets_manager.actions.import_.phase import AlbumServices, FolderRules
from beets_manager.actions.import_.strip import FlacStripper, flac_stripper
from beets_manager.actions.import_.transaction import AlbumTransaction
from beets_manager.core.albums.album import AlbumImport, Proposed, manifest
from beets_manager.core.cache.store import MeasurementCache
from beets_manager.core.library.backend import (
    AlbumAdded,
    AlbumImported,
    ArtSet,
    Candidate,
    ItemCopied,
    ItemWritten,
    PlannedFile,
    PlannedTags,
)
from beets_manager.core.library.records import AlbumRecord, ItemRecord
from beets_manager.core.plan.store import ResultStore
from tests.fakes import FakeLibrary, content_mime_type

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from contextlib import ExitStack

    from music_manager_runtime.journal import JournalStore

    from beets_manager.actions.import_.journal.events import JournalEvent
    from beets_manager.core.library.backend import (
        AlbumImporter,
        FieldValue,
        ImportEvent,
        ImportRequest,
        LibraryBackend,
    )
    from tests.beets_env import BeetsEnv

ALBUM_FOLDER = Path("A/B")
TITLES = ("One", "Two")
FIELDS: dict[str, FieldValue] = {"category": "noise", "missing": 0}
TAGGED = b" tagged"
IMAGE_TYPES = {"image/jpeg": "jpg", "image/png": "png"}
AUDIO_EXTENSIONS = frozenset({"flac", "mp3"})


class SimulatedCrash(BaseException):
    """Stops the process at a checkpoint as SIGKILL would: nothing runs after it."""


@dataclass
class FaultAt:
    """Raises ``error`` at checkpoint number ``at``, counting from 0."""

    at: int | None
    error: type[BaseException] = SimulatedCrash
    reached: int = 0

    def __call__(self) -> None:
        index = self.reached
        self.reached += 1
        if index == self.at:
            raise self.error


class LibraryWriter(Protocol):
    """Writes rows as the beets importer would, below the ``LibraryBackend`` API."""

    def add_album(
        self, request: ImportRequest, sources: Sequence[tuple[str, Path]]
    ) -> tuple[int, tuple[int, ...]]: ...

    def set_item_path(self, item_id: int, path: Path) -> None: ...

    def set_art(self, album_id: int, path: Path) -> None: ...


@dataclass
class FakeWriter:
    library: FakeLibrary

    def add_album(
        self, request: ImportRequest, sources: Sequence[tuple[str, Path]]
    ) -> tuple[int, tuple[int, ...]]:
        album_id = max(self.library.records, default=0) + 1
        first_item = max(self.library.items, default=0) + 1
        item_ids = tuple(range(first_item, first_item + len(sources)))
        self.library.records[album_id] = AlbumRecord(
            id=album_id,
            albumartist="A",
            album="B",
            year=2000,
            mb_albumid=request.release_id,
            manual_id="",
            discogs_albumid=0,
            path=request.folder,
            artpath=None,
            genres=(),
            category="noise",
            missing=0,
            missing_note="",
            check_overrides="",
        )
        for number, (item_id, (title, source)) in enumerate(
            zip(item_ids, sources, strict=True), start=1
        ):
            self.library.items[item_id] = ItemRecord(
                id=item_id,
                album_id=album_id,
                path=source,
                title=title,
                disc=1,
                track=number,
                format="FLAC",
            )
        return album_id, item_ids

    def set_item_path(self, item_id: int, path: Path) -> None:
        item = self.library.items[item_id].model_copy(update={"path": path})
        self.library.items[item_id] = item
        if item.album_id is not None:
            album = self.library.records[item.album_id]
            self.library.records[item.album_id] = album.model_copy(
                update={"path": path.parent}
            )

    def set_art(self, album_id: int, path: Path) -> None:
        album = self.library.records[album_id].model_copy(update={"artpath": path})
        self.library.records[album_id] = album


@dataclass
class BeetsWriter:
    library: Library

    def add_album(
        self, request: ImportRequest, sources: Sequence[tuple[str, Path]]
    ) -> tuple[int, tuple[int, ...]]:
        items = [
            Item(
                path=os.fsencode(source),
                title=title,
                track=number,
                artist="A",
                albumartist="A",
                album="B",
                mb_albumid=request.release_id,
            )
            for number, (title, source) in enumerate(sources, start=1)
        ]
        album = self.library.add_album(items)
        assert album.id is not None
        return album.id, tuple(item.id for item in items if item.id is not None)

    def set_item_path(self, item_id: int, path: Path) -> None:
        item = self.library.get_item(item_id)
        assert item is not None
        item.path = os.fsencode(path)
        item.store()

    def set_art(self, album_id: int, path: Path) -> None:
        album = self.library.get_album(album_id)
        assert album is not None
        album.artpath = os.fsencode(path)
        album.store()


@dataclass
class ScriptedImporter:
    """Does what a beets copy-mode import does, in order, reporting each event."""

    writer: LibraryWriter
    library_dir: Path
    write_tags: bool = True

    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        folder = request.folder
        # beets copies a file without an extension to one with it, in place.
        _ = shutil.copyfile(folder / "untitled", folder / "untitled.txt")
        sources = [(title, folder / f"0{n}.flac") for n, title in enumerate(TITLES, 1)]
        album_dir = self.library_dir / ALBUM_FOLDER
        destinations = [album_dir / f"0{n} {t}.flac" for n, t in enumerate(TITLES, 1)]
        created = [
            d
            for d in (album_dir, album_dir.parent, album_dir.parent.parent)
            if not d.exists()
        ]
        art = album_dir / "cover.jpg"
        album_id, item_ids = self.writer.add_album(request, sources)
        observe(
            AlbumAdded(
                album_id=album_id,
                item_ids=item_ids,
                sources=tuple(source for _, source in sources),
                planned_destinations=tuple(destinations),
                planned_art=() if art.exists() else (art,),
                created_dirs=tuple(created),
            )
        )
        for item_id, (_, source), destination in zip(
            item_ids, sources, destinations, strict=True
        ):
            destination.parent.mkdir(parents=True, exist_ok=True)
            _ = shutil.copyfile(source, destination)
            self.writer.set_item_path(item_id, destination)
            observe(ItemCopied(item_id=item_id, destination=destination))
        for item_id, destination in zip(item_ids, destinations, strict=True):
            if self.write_tags:
                _ = destination.write_bytes(destination.read_bytes() + TAGGED)
                observe(ItemWritten(item_id=item_id))
        _ = shutil.copyfile(folder / "cover.jpg", art)
        self.writer.set_art(album_id, art)
        observe(ArtSet(path=art))
        observe(AlbumImported(album_id=album_id))


type Snapshot = tuple[list[tuple[str, ...]], dict[str, bytes]]


@dataclass
class Scenario:
    """A download folder, its plan, and a library, fake or beets, under ``root``."""

    root: Path
    library: LibraryBackend
    writer: LibraryWriter
    cache: MeasurementCache
    emitted: list[str] = field(default_factory=list[str])

    @classmethod
    def fake(cls, root: Path, resources: ExitStack) -> Scenario:
        library = FakeLibrary(root / "music", {})
        return cls._prepared(root, library, FakeWriter(library), resources)

    @classmethod
    def beets(cls, root: Path, env: BeetsEnv, resources: ExitStack) -> Scenario:
        writer = BeetsWriter(Library(env.library_path, str(env.music)))
        return cls._prepared(root, env.open(), writer, resources)

    @classmethod
    def _prepared(
        cls,
        root: Path,
        library: LibraryBackend,
        writer: LibraryWriter,
        resources: ExitStack,
    ) -> Scenario:
        folder = root / "downloads/album"
        folder.mkdir(parents=True)
        library.directory.mkdir(parents=True, exist_ok=True)
        for name, content in (
            ("01.flac", b"one"),
            ("02.flac", b"two"),
            ("back.png", b"png back"),
            ("cover.jpg", b"jpeg"),
            ("inlay.png", b"jpeg inlay"),
            ("untitled", b"x"),
        ):
            _ = (folder / name).write_bytes(content)
        cache = MeasurementCache.open(root / "cache/checks.sqlite3")
        return cls(root, library, writer, resources.enter_context(cache))

    @property
    def folder(self) -> Path:
        return self.root / "downloads/album"

    @property
    def plans(self) -> ResultStore:
        return ResultStore(self.root / "cache/plans/lookups")

    @property
    def journals(self) -> JournalStore[JournalEvent]:
        return album_journals(self.root / "state/journal")

    def plan(self) -> AlbumImport:
        scanned = [
            ScannedFile(path, FileStamp.of(path))
            for path in sorted(self.folder.iterdir())
        ]
        files = tuple(
            PlannedFile(
                source=self.folder / f"0{n}.flac",
                destination=ALBUM_FOLDER / f"0{n} {t}.flac",
                fields={},
                tags=PlannedTags(normalized=(), raw=(), genres=()),
            )
            for n, t in enumerate(TITLES, 1)
        )
        album = AlbumImport(
            import_id="plan-1",
            folder=self.folder,
            release_id="rel-1",
            match=Candidate(
                release_id="rel-1",
                artist="A",
                album="B",
                year=2000,
                source="MusicBrainz",
                tracks=len(TITLES),
                similarity=1,
            ),
            manifest=manifest(self.folder, scanned),
            files=files,
            category=Proposed(value="noise", source="albums by A"),
            genres=(),
            missing=0,
            missing_note="",
        )
        self.plans.save(self.folder, {})
        return album

    def services(self, notices: list[str]) -> AlbumServices:
        return AlbumServices(
            library=self.library,
            forget=self.plans.remove,
            folders=FolderRules(content_mime_type, IMAGE_TYPES, AUDIO_EXTENSIONS),
            replaced=self.root / "replaced",
            measurements=self.cache,
            notify=notices.append,
            emit=self.emitted.append,
            detail=lambda _: None,
        )

    def transaction(
        self,
        notices: list[str],
        fault: Callable[[], None],
        abort: Callable[[], None] = lambda: None,
        importer: AlbumImporter | None = None,
        stripper: FlacStripper | None = None,
    ) -> AlbumTransaction:
        return AlbumTransaction(
            services=self.services(notices),
            journals=self.journals,
            importer=importer or ScriptedImporter(self.writer, self.library.directory),
            stripper=stripper or flac_stripper(RecordedRunner(())),
            abort_checkpoint=abort,
            metrics=MetricsRecorder(1),
            fault=fault,
        )

    def recovery(
        self, notices: list[str], fault: Callable[[], None] = lambda: None
    ) -> AlbumRecovery:
        return AlbumRecovery(self.journals, self.services(notices), fault=fault)

    def state(self) -> Snapshot:
        """The library rows and every file, by path relative to ``root``."""
        rows = sorted(
            (
                album.albumartist,
                album.album,
                album.mb_albumid,
                self._relative(album.path),
                self._relative(album.artpath),
                *(
                    self._relative(item.path)
                    for item in self.library.album_items(album.id)
                ),
            )
            for album in self.library.albums()
        )
        files = {
            self._relative(path): path.read_bytes()
            for top in (self.library.directory, self.folder)
            for path in sorted(top.rglob("*"))
            if path.is_file()
        }
        return rows, files

    def plan_and_journals(self) -> tuple[bool, list[str]]:
        return self.plans.path(self.folder).exists(), [
            p.name for p in self.journals.pending()
        ]

    def _relative(self, path: Path | None) -> str:
        return "" if path is None else str(path.relative_to(self.root))
