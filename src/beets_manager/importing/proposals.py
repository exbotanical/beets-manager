from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.importing.plan import Proposed

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping, Sequence
    from pathlib import Path

    from beets_manager.library.backend import Candidate, MatchReport, ReleaseTrack
    from beets_manager.library.records import AlbumRecord, ItemRecord

PERCENT = 100
MAX_GENRES = 5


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


def describe_candidate(match: Candidate) -> str:
    year = f" ({match.year})" if match.year else ""
    tracks = f"{match.tracks} track" + ("" if match.tracks == 1 else "s")
    return (
        f"{match.similarity * PERCENT:.1f}%  {match.artist} - {match.album}{year},"
        f" {tracks}, {match.source} {match.release_id}"
    )


def missing_note(tracks: Sequence[ReleaseTrack]) -> str:
    """Describe the unmatched tracks as the ``missing_note`` field of the library does.

    The result reads ``missing N of M: #<disc>-<track> <title>; ...``, and a disc of
    which no track is present reads ``disc N (K tracks)``.
    """
    missing = [track for track in tracks if not track.matched]
    if not missing:
        return ""
    sizes = Counter(track.disc for track in tracks)
    by_disc: defaultdict[int, list[ReleaseTrack]] = defaultdict(list)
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


def genre_spellings(albums: Iterable[AlbumRecord]) -> dict[str, str]:
    """Map each library genre, case-folded, to its spelling on the most albums."""
    counts = Counter(genre for album in albums for genre in album.genres)
    spellings: dict[str, str] = {}
    for genre, _ in counts.most_common():
        _ = spellings.setdefault(genre.casefold(), genre)
    return spellings


def artist_genres(albums_by_artist: Sequence[AlbumRecord]) -> tuple[str, ...]:
    """Return the genres of the artist's albums, most common first."""
    counts = Counter(genre for album in albums_by_artist for genre in album.genres)
    return tuple(genre for genre, _ in counts.most_common())


def proposed_genres(
    sources: Sequence[GenreSource], spellings: Mapping[str, str]
) -> tuple[Proposed, ...]:
    """Return at most ``MAX_GENRES`` genres, the first source's genres first.

    A genre that an earlier source proposed, in any case, is not proposed again, and
    a genre that the library has, in any case, gets the library's spelling.
    """
    proposed: dict[str, Proposed] = {}
    for source in sources:
        for genre in source.genres:
            name = genre.strip()
            key = name.casefold()
            if name and key not in proposed:
                proposed[key] = Proposed(
                    value=spellings.get(key, name), source=source.name
                )
    return tuple(proposed.values())[:MAX_GENRES]


def replacement_target(
    report: MatchReport,
    items_of: Callable[[int], Sequence[ItemRecord]],
    library: Path,
) -> AlbumRecord | None:
    """Return the one album that blocks the import, if the import may replace it.

    It must be outside the archive, with every file in one folder in the library.
    """
    blocking = {album.id: album for album in (*report.existing, *report.duplicates)}
    if len(blocking) != 1:
        return None
    (album,) = blocking.values()
    folders = {item.path.parent for item in items_of(album.id)}
    if album.archive or len(folders) != 1:
        return None
    (folder,) = folders
    return album if folder.is_relative_to(library) and folder != library else None


def failure_reason(
    report: MatchReport, *, forced: bool, replaced: AlbumRecord | None
) -> str | None:
    """Return why the import cannot go ahead, or None.

    ``forced`` waives the similarity threshold, as a release that --id names does.
    """
    best = report.best
    if not forced and best.similarity < report.minimum_similarity:
        return (
            f"best match {best.similarity * PERCENT:.1f}% is below"
            f" {report.minimum_similarity * PERCENT:.0f}%"
        )
    if report.unmatched_files:
        return f"{report.unmatched_files} files match no track of the release"
    replaced_id = None if replaced is None else replaced.id
    for album in report.existing:
        if album.id != replaced_id:
            return f"the release is already in the library at {album.path}"
    for album in report.duplicates:
        if album.id != replaced_id:
            return f"beets would skip it as a duplicate of {album.path}"
    return None
