from collections import Counter, defaultdict
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Annotated, Literal

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.common.stored_paths import StoredPath
from beets_manager.common.text import plural
from beets_manager.core.albums.album import Proposed
from beets_manager.core.albums.vocabulary import genre_key, name_key

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from beets_manager.core.albums.vocabulary import Vocabulary
    from beets_manager.core.library.backend import Candidate, MatchReport, Track
    from beets_manager.core.library.records import AlbumRecord, ItemRecord

PERCENT = 100
MAX_GENRES = 5
# The source of the proposals that the library album an import replaces gives.
REPLACED = "the album it replaces"


@dataclass(frozen=True, slots=True)
class Tally:
    """The most common value among ``count`` values, or "" when there are none."""

    value: str
    count: int


@dataclass(frozen=True, slots=True)
class GenreSource:
    """The genres that one source proposes, most likely first."""

    name: str
    genres: Sequence[str]


def candidate_summary(match: Candidate) -> str:
    """Return the candidate's artist, album, year, and track count."""
    year = f" ({match.year})" if match.year else ""
    return f"{match.artist} - {match.album}{year}, {plural(match.tracks, 'track')}"


def describe_candidate(match: Candidate) -> str:
    return (
        f"{match.similarity * PERCENT:.1f}%  {candidate_summary(match)},"
        f" {match.source} {match.release_id}"
    )


def missing_note(tracks: Sequence[Track], missing: Sequence[Track]) -> str:
    """Describe the ``missing`` tracks of ``tracks`` as the library's field does.

    The result reads ``missing N of M: #<disc>-<track> <title>; ...``, and a disc of
    which no track is present reads ``disc N (K tracks)``.
    """
    if not missing:
        return ""
    sizes = Counter(track.disc for track in tracks)
    by_disc: defaultdict[int, list[Track]] = defaultdict(list)
    for track in missing:
        by_disc[track.disc].append(track)
    several = len(sizes) > 1
    parts: list[str] = []
    for disc, absent in sorted(by_disc.items()):
        if several and len(absent) == sizes[disc]:
            parts.append(f"disc {disc} ({len(absent)} tracks)")
            continue
        prefix = f"{disc}-" if several else ""
        parts.extend(f"#{prefix}{track.number} {track.title}" for track in absent)
    return f"missing {len(missing)} of {len(tracks)}: " + "; ".join(parts)


def most_common(values: Iterable[str]) -> Tally:
    counts = Counter(value for value in values if value)
    if not counts:
        return Tally("", 0)
    return Tally(counts.most_common(1)[0][0], counts.total())


def artist_genres(albums_by_artist: Sequence[AlbumRecord]) -> tuple[str, ...]:
    """Return the genres of the artist's albums, most common first."""
    counts = Counter(genre for album in albums_by_artist for genre in album.genres)
    return tuple(genre for genre, _ in counts.most_common())


def proposed_genres(
    sources: Sequence[GenreSource], vocabulary: Vocabulary
) -> tuple[Proposed, ...]:
    """Return the genres of ``sources``, the first source's genres first.

    A genre that names a category is dropped, a genre that an earlier source proposed
    under the same ``genre_key`` is not proposed again, and each genre takes the
    library's spelling.
    """
    proposed: dict[str, Proposed] = {}
    for source in sources:
        for genre in source.genres:
            name = genre.strip()
            key = genre_key(name)
            if key and key not in proposed and not vocabulary.names_category(name):
                proposed[key] = Proposed(
                    value=vocabulary.spelling(name), source=source.name
                )
    return tuple(proposed.values())


def proposed_category(
    known: Proposed | None,
    hints: Sequence[GenreSource],
    genres: Sequence[Proposed],
    vocabulary: Vocabulary,
) -> Proposed | None:
    """Return ``known``, the category of the replaced album or the artist's albums.

    Otherwise the category is that of the library albums that share the most of
    ``genres``, and then the library category that the most genres of ``hints``
    name, the earlier genre on a tie. The name of each source of ``hints`` is the
    possessive that names one of its genres, such as "the files'". None is the
    result when no library category fits.
    """
    if known is not None:
        return known
    category = _shared_category(genres, vocabulary)
    return _named_category(hints, vocabulary) if category is None else category


class Relation(StrEnum):
    """How a library album blocks an import of a release."""

    # The album is the release, already in the library.
    EXISTING = "existing"
    # beets would skip the release as a duplicate of the album.
    DUPLICATE = "duplicate"
    # The album has the album artist and album of the release's best match.
    SAME_NAME = "same_name"


class ManyBlocking(FrozenModel):
    """Several library albums, at ``albums``, block the import; one can be replaced."""

    kind: Literal["many_blocking"] = "many_blocking"
    albums: tuple[StoredPath | None, ...]


class SplitAlbum(FrozenModel):
    """The blocking album at ``album`` has its files in ``folders`` folders."""

    kind: Literal["split_album"] = "split_album"
    album: StoredPath | None
    relation: Relation
    folders: int


class OutsideLibrary(FrozenModel):
    """The blocking album's folder, ``album``, is no folder inside ``library``."""

    kind: Literal["outside_library"] = "outside_library"
    album: StoredPath | None
    relation: Relation
    library: StoredPath


# Why the import may not replace the library albums that block it.
type Unreplaceable = Annotated[
    ManyBlocking | SplitAlbum | OutsideLibrary, Field(discriminator="kind")
]


class BelowThreshold(FrozenModel):
    """The best match's similarity is below the threshold; both run from 0 to 1."""

    kind: Literal["below_threshold"] = "below_threshold"
    similarity: float
    threshold: float


@dataclass(frozen=True, slots=True)
class Blockers:
    """The library albums of a release, and those beets would skip it as a copy of."""

    existing: Sequence[AlbumRecord]
    duplicates: Sequence[AlbumRecord]


def replacement_target(
    best: Candidate,
    blockers: Blockers,
    albums: Iterable[AlbumRecord],
    items_of: Callable[[int], Sequence[ItemRecord]],
    library: Path,
) -> AlbumRecord | Unreplaceable | None:
    """Return the one album that blocks the import, or why it cannot be replaced.

    None means that no album blocks the import. Besides ``blockers``, each album of
    ``albums`` blocks it whose album artist and album equal those of ``best`` under
    ``name_key``. The album that the import replaces has every file in one folder
    inside the library.
    """
    named = _same_name(best, albums)
    blocking = {
        album.id: album for album in (*blockers.existing, *blockers.duplicates, *named)
    }
    if not blocking:
        return None
    if len(blocking) > 1:
        return ManyBlocking(albums=tuple(album.path for album in blocking.values()))
    (album,) = blocking.values()
    folders = {item.path.parent for item in items_of(album.id)}
    relation = _relation(blockers, album)
    if len(folders) != 1:
        return SplitAlbum(album=album.path, relation=relation, folders=len(folders))
    (folder,) = folders
    if not folder.is_relative_to(library) or folder == library:
        return OutsideLibrary(album=album.path, relation=relation, library=library)
    return album


def match_failure(report: MatchReport, *, forced: bool) -> BelowThreshold | None:
    """Return why the best match does not fit the folder, or None.

    ``forced`` waives the similarity threshold, as a release that --id names does.
    """
    best = report.best
    if not forced and best.similarity < report.minimum_similarity:
        return BelowThreshold(
            similarity=best.similarity, threshold=report.minimum_similarity
        )
    return None


def _named_category(
    hints: Sequence[GenreSource], vocabulary: Vocabulary
) -> Proposed | None:
    sources: dict[str, str] = {}
    counts: Counter[str] = Counter()
    for hint in hints:
        for genre in hint.genres:
            name = genre.strip()
            if category := vocabulary.named_category(name):
                counts[category] += 1
                _ = sources.setdefault(category, f"{hint.name} genre {name}")
    if not counts:
        return None
    category = counts.most_common(1)[0][0]
    return Proposed(value=category, source=sources[category])


def _shared_category(
    genres: Sequence[Proposed], vocabulary: Vocabulary
) -> Proposed | None:
    """Return the category with the most genres of ``genres`` on its library albums.

    A tie goes to the category of more library albums, and then to the category that
    sorts first.
    """
    keys = {genre_key(genre.value): genre.value for genre in genres}
    weights: Counter[str] = Counter()
    shared: defaultdict[str, set[str]] = defaultdict(set)
    for album in vocabulary.albums:
        if common := keys.keys() & album.genres:
            weights[album.category] += len(common)
            shared[album.category] |= common
    if not weights:
        return None
    albums = Counter(album.category for album in vocabulary.albums)
    category = min(weights, key=lambda name: (-weights[name], -albums[name], name))
    names = ", ".join(name for key, name in keys.items() if key in shared[category])
    return Proposed(value=category, source=f"library albums with {names}")


def _same_name(best: Candidate, albums: Iterable[AlbumRecord]) -> list[AlbumRecord]:
    name = (name_key(best.artist), name_key(best.album))
    return [
        album
        for album in albums
        if (name_key(album.albumartist), name_key(album.album)) == name
    ]


def _relation(blockers: Blockers, album: AlbumRecord) -> Relation:
    if album in blockers.existing:
        return Relation.EXISTING
    if album in blockers.duplicates:
        return Relation.DUPLICATE
    return Relation.SAME_NAME


@dataclass(frozen=True, slots=True)
class AlbumProposals:
    # None when no source names a category.
    category: Proposed | None
    genres: tuple[Proposed, ...]
    # The genres that the sources gave and the vocabulary denies.
    denied: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LibraryAlbums:
    """The library albums that a release's proposals come from.

    ``by_artist`` are the albums by the release's artist, and ``replaced`` the
    album that the import replaces, if any.
    """

    by_artist: Sequence[AlbumRecord]
    replaced: AlbumRecord | None = None


def album_proposals(
    best: Candidate,
    albums: LibraryAlbums,
    release_genres: Sequence[str],
    tag_genres: Sequence[str],
    vocabulary: Vocabulary,
) -> AlbumProposals:
    """Propose the category and at most ``MAX_GENRES`` genres of a release.

    They come from the album that the import replaces, then from the release's
    metadata source, from the library albums by its artist, and from the genres in
    its files' tags. The category is that of the replaced album, when it has one;
    otherwise it comes from the first ``MAX_GENRES`` genres of those sources,
    denied or not.
    """
    by_artist, replaced = albums.by_artist, albums.replaced
    artist_albums = f"albums by {best.artist}"
    genres = proposed_genres(
        [
            GenreSource(REPLACED, () if replaced is None else replaced.genres),
            GenreSource(f"{best.source} release", release_genres),
            GenreSource(artist_albums, artist_genres(by_artist)),
            GenreSource("the files' tags", tag_genres),
        ],
        vocabulary,
    )
    hints = [
        GenreSource(f"the {best.source} release's", release_genres),
        GenreSource("the files'", tag_genres),
    ]
    tally = most_common(album.category for album in by_artist)
    own = "" if replaced is None else replaced.category
    known = (
        Proposed(value=own, source=REPLACED)
        if own
        else Proposed(value=tally.value, source=artist_albums)
        if tally.value
        else None
    )
    category = proposed_category(known, hints, genres[:MAX_GENRES], vocabulary)
    allowed = tuple(genre for genre in genres if not vocabulary.denies(genre.value))
    denied = tuple(genre.value for genre in genres if vocabulary.denies(genre.value))
    return AlbumProposals(category, allowed[:MAX_GENRES], denied)
