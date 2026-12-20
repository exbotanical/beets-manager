from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Literal, Protocol

from music_manager_runtime.config import FrozenModel
from pydantic import Field

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from beets_manager.library.records import AlbumRecord, ItemRecord
    from beets_manager.library.selectors import QueryWords, Selector

type FieldValue = str | int | tuple[str, ...]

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

    path: Path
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


class PlannedFile(FrozenModel):
    source: Path
    destination: Path


class Matcher(Protocol):
    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome: ...

    def preview(self, replacing: int | None) -> tuple[PlannedFile, ...]:
        """Return the library paths the files of the last match would get.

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
    sources: tuple[Path, ...]
    planned_destinations: tuple[Path, ...]
    planned_art: tuple[Path, ...]
    created_dirs: tuple[Path, ...]


class ItemCopied(FrozenModel):
    kind: Literal["item_copied"] = "item_copied"
    item_id: int
    destination: Path


class ItemWritten(FrozenModel):
    kind: Literal["item_written"] = "item_written"
    item_id: int


class ArtSet(FrozenModel):
    kind: Literal["art_set"] = "art_set"
    path: Path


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
