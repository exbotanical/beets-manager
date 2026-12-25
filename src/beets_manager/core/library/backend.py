from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Literal, Protocol, assert_never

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
    # The fields of beets' duplicate keys, and the best candidate's values of them.
    duplicate_fields: tuple[str, ...]
    duplicate_key: tuple[str, ...]
    # The album field that stores the release ID of the best candidate's source.
    release_field: str
    minimum_similarity: float
    # The metadata sources whose search or lookup failed, so the match lacks them.
    failed_sources: tuple[str, ...] = ()
    # Whether every release of the best candidate's release group has sides.
    sided: bool = False

    @property
    def best(self) -> Candidate:
        return self.candidates[0]


class SourceError(FrozenModel):
    """``source`` failed; ``message`` is the error that beets logged for it."""

    kind: Literal["source_error"] = "source_error"
    source: str
    message: str


class ReleaseNotFound(FrozenModel):
    kind: Literal["release_not_found"] = "release_not_found"
    source: str
    release_id: str


class GroupUnlisted(FrozenModel):
    """``source`` lists no releases of a group; ``error`` is the request's, if any."""

    kind: Literal["group_unlisted"] = "group_unlisted"
    source: str
    group_id: str
    error: str | None = None


class NoReleaseGroups(FrozenModel):
    """``source`` has no release groups to list."""

    kind: Literal["no_release_groups"] = "no_release_groups"
    source: str


class ReleaseUnread(FrozenModel):
    """``source`` did not return a release; ``message`` is the error beets logged."""

    kind: Literal["release_unread"] = "release_unread"
    source: str
    release_id: str
    message: str | None


type SourceProblem = Annotated[
    SourceError | ReleaseNotFound | GroupUnlisted | NoReleaseGroups | ReleaseUnread,
    Field(discriminator="kind"),
]


class SourceFailure(FrozenModel):
    """A metadata source answered a lookup with an error, or with no release."""

    problem: SourceProblem


def source_failure_text(failure: SourceFailure) -> str:
    problem = failure.problem
    match problem:
        case SourceError(message=message):
            return message
        case ReleaseNotFound(source=source, release_id=release_id):
            return f"{source} has no release {release_id}"
        case GroupUnlisted(source=source, group_id=group_id, error=error):
            unlisted = f"{source} lists no releases of {group_id}"
            return unlisted if error is None else f"{unlisted}: {error}"
        case NoReleaseGroups(source=source):
            return f"{source} has no release groups"
        case ReleaseUnread(source=source, release_id=release_id, message=message):
            return f"{source} release {release_id}: {message or 'it is not found'}"
        case _:
            assert_never(problem)


class NoCandidates(FrozenModel):
    """Every metadata source answered the lookup with no release."""

    kind: Literal["no_candidates"] = "no_candidates"


class UnreadableFiles(FrozenModel):
    """beets cannot read a file's tags; ``error`` is the error it raised."""

    kind: Literal["unreadable_files"] = "unreadable_files"
    error: str


class SourceFailed(FrozenModel):
    kind: Literal["source_failed"] = "source_failed"
    failure: SourceFailure


class EmptyGroup(FrozenModel):
    """The release group that the release ID names has no releases."""

    kind: Literal["empty_group"] = "empty_group"
    source: str
    group_id: str


# Why a lookup found no candidate.
type Unmatched = NoCandidates | UnreadableFiles | SourceFailed | EmptyGroup


@dataclass(frozen=True, slots=True)
class NoMatch:
    reason: Unmatched
    failed_sources: tuple[str, ...] = ()


type MatchOutcome = MatchReport | NoMatch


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


class MatchedFile(FrozenModel):
    """A file of a match, its beets fields, and its tag changes.

    ``fields`` are the item's fields after the match, without its IDs and path.
    """

    source: StoredPath
    fields: Mapping[str, StoredValue]
    tags: PlannedTags


class PlannedFile(MatchedFile):
    """A matched file and its path relative to the library folder.

    The path depends on the library's albums and on the album that the import
    replaces.
    """

    destination: StoredPath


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

    def preview(self) -> tuple[MatchedFile, ...]:
        """Return the beets fields and tag changes of the files of the last match."""
        ...

    def destinations(
        self, files: Sequence[MatchedFile], replacing: int | None
    ) -> tuple[PlannedFile, ...]:
        """Return each of ``files`` with the library path that it would get.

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


@dataclass(frozen=True, slots=True)
class LibraryAlbum:
    """An album of the library, by its ID, album artist, album, and year (0 unset)."""

    album_id: int
    artist: str
    album: str
    year: int


@dataclass(frozen=True, slots=True)
class NoPlannedCandidate:
    """No candidate of the import has the planned release ID; ``offered`` are theirs."""

    release_id: str
    offered: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DuplicateInLibrary:
    """The library has ``albums``, of which beets would make the import a duplicate."""

    albums: tuple[LibraryAlbum, ...]


# Why the backend skipped an import.
type ImportSkip = NoPlannedCandidate | DuplicateInLibrary


class AlbumImporter(Protocol):
    def import_album(
        self, request: ImportRequest, observe: Callable[[ImportEvent], None]
    ) -> ImportSkip | None:
        """Import one album and pass each event to ``observe`` as it happens.

        ``observe`` receives ``AlbumAdded`` before the backend commits the rows.
        The result is why the backend skipped the album, or None.
        """
        ...
