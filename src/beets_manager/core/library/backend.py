from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, Protocol

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.common.stored_paths import StoredPath
from beets_manager.core.library.retag import TagChange

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.core.library.records import AlbumRecord, ItemRecord
    from beets_manager.core.library.selectors import QueryWords, Selector

type FieldValue = str | int | tuple[str, ...]
# A beets field value as a match result stores it; a list is stored as a tuple.
type StoredValue = str | int | float | bool | tuple[str, ...] | None

# The reason of a lookup that every metadata source answered with no release.
NO_CANDIDATES = "no candidates"


class LibraryBackend(Protocol):
    """The library operations that every service uses; no operation deletes a file."""

    @property
    def directory(self) -> Path: ...

    def albums(self, selector: Selector | None = None) -> list[AlbumRecord]: ...

    def album(self, album_id: int) -> AlbumRecord | None: ...

    def album_items(self, album_id: int) -> list[ItemRecord]: ...

    def items_under(self, path: Path) -> list[ItemRecord]: ...

    def set_fields(self, album_id: int, fields: Mapping[str, FieldValue]) -> None: ...

    def remove_album(self, album_id: int) -> None: ...

    def move_album(self, album_id: int) -> AlbumRecord: ...

    def parse_query(self, text: str) -> QueryWords: ...


@dataclass(frozen=True, slots=True)
class Candidate:
    release_id: str
    artist: str
    album: str
    year: int | None
    source: str
    tracks: int
    similarity: float


class Track(FrozenModel):
    """A track of a release, by its disc and its number on that disc."""

    disc: int
    number: int
    title: str


class AssignedFile(FrozenModel):
    """A file of a folder and the release track that beets assigned it."""

    path: StoredPath
    track: Track


@dataclass(frozen=True, slots=True)
class MatchReport:
    candidates: tuple[Candidate, ...]
    # The files that beets assigned to tracks of the best candidate.
    assigned: tuple[AssignedFile, ...]
    # The files that match no track of the best candidate.
    unassigned: tuple[Path, ...]
    tag_genres: tuple[str, ...]
    # The best candidate's genres: its Discogs styles, or its MusicBrainz genres.
    release_genres: tuple[str, ...]
    # Library albums of the same release, and albums an import would skip as duplicates.
    existing: tuple[AlbumRecord, ...]
    duplicates: tuple[AlbumRecord, ...]
    duplicate_key: tuple[str, ...]
    minimum_similarity: float
    # The metadata sources whose search or lookup failed, so the match lacks them.
    failed_sources: tuple[str, ...] = ()
    # Whether every release of the best candidate's release group has sides.
    sided: bool = False

    @property
    def best(self) -> Candidate:
        return self.candidates[0]


@dataclass(frozen=True, slots=True)
class NoMatch:
    reason: str
    failed_sources: tuple[str, ...] = ()


type MatchOutcome = MatchReport | NoMatch


@dataclass(frozen=True, slots=True)
class SourceFailure:
    """A metadata source answered a lookup with an error, or with no release."""

    message: str


class ReleaseCatalog(Protocol):
    def tracks(self, source: str, release_id: str) -> tuple[Track, ...] | SourceFailure:
        """Return the tracks of the release that ``source``, a label, names by ID."""
        ...


class PlannedTags(FrozenModel):
    """How importing a file changes its tags, apart from its genres.

    ``normalized`` names each tag by its beets field, as mediafile reads it, and
    ``raw`` by the key that the file's format gives it; ``genres`` are the file's
    genres now, and ``error`` says why the file's tags were not read.
    """

    normalized: tuple[TagChange, ...]
    raw: tuple[TagChange, ...]
    genres: tuple[str, ...]
    error: str = ""


class PlannedFile(FrozenModel):
    """A file of a match, its library path, its beets fields, and its tag changes.

    ``fields`` are the item's fields after the match, without its IDs and path.
    """

    source: StoredPath
    destination: StoredPath
    fields: Mapping[str, StoredValue]
    tags: PlannedTags


@dataclass(frozen=True, slots=True)
class PathSegment:
    """One segment of a library path: the text beets renders, or its template.

    A pending segment's ``text`` is the template source, and ``waiting_on`` names
    the fields and functions that it needs and that are not yet known; it is empty
    when the segment cannot be analysed.
    """

    text: str
    pending: bool
    waiting_on: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ChosenFile:
    """Where a file goes for an import that assigns the chosen fields.

    ``destination`` is beets' path relative to the library folder, ``segments`` the
    same path by template segment, and ``genre_tags`` the changes of the file's
    genre tag by its format's key.
    """

    source: Path
    destination: Path
    segments: tuple[PathSegment, ...]
    genre_tags: tuple[TagChange, ...]
    error: str = ""


class Matcher(Protocol):
    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome: ...

    def preview(self, replacing: int | None) -> tuple[PlannedFile, ...]:
        """Return the library paths the files of the last match would get.

        ``replacing`` names a library album that the import removes first.
        """
        ...

    def chosen(
        self,
        files: Sequence[PlannedFile],
        fields: Mapping[str, FieldValue],
        replacing: int | None,
    ) -> tuple[ChosenFile, ...]:
        """Return each file's path and genre tag changes for an import of ``fields``.

        ``replacing`` names a library album that the import removes first.
        """
        ...


class AlbumAdded(FrozenModel):
    """The album's rows exist; its files are about to be copied from ``sources``.

    ``planned_art`` lists every path the album art may get that no file had yet, so
    that rollback deletes an art file copied before ``art_set`` was reported.
    """

    kind: Literal["album_added"] = "album_added"
    album_id: int
    item_ids: tuple[int, ...]
    sources: tuple[StoredPath, ...]
    planned_destinations: tuple[StoredPath, ...]
    planned_art: tuple[StoredPath, ...]
    created_dirs: tuple[StoredPath, ...]


class ItemCopied(FrozenModel):
    kind: Literal["item_copied"] = "item_copied"
    item_id: int
    destination: StoredPath


class ItemWritten(FrozenModel):
    kind: Literal["item_written"] = "item_written"
    item_id: int


class ArtSet(FrozenModel):
    kind: Literal["art_set"] = "art_set"
    path: StoredPath


class AlbumImported(FrozenModel):
    kind: Literal["album_imported"] = "album_imported"
    album_id: int


type ImportEvent = Annotated[
    AlbumAdded | ItemCopied | ItemWritten | ArtSet | AlbumImported,
    Field(discriminator="kind"),
]


@dataclass(frozen=True, slots=True)
class ImportRequest:
    folder: Path
    release_id: str
    fields: Mapping[str, FieldValue]
    replacing: int | None


class AlbumImporter(Protocol):
    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> None:
        """Import one album and pass each event to ``observe`` as it happens.

        ``observe`` receives ``AlbumAdded`` before the backend commits the rows.
        """
        ...
