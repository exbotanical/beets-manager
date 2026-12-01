from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.importing.plan import Proposed
from beets_manager.text import plural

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
    return (
        f"{match.similarity * PERCENT:.1f}%  {match.artist} - {match.album}{year},"
        f" {plural(match.tracks, 'track')}, {match.source} {match.release_id}"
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


@dataclass(frozen=True, slots=True)
class Unreplaceable:
    """Why the import may not replace the library albums that block it."""

    reason: str


def replacement_target(
    report: MatchReport,
    items_of: Callable[[int], Sequence[ItemRecord]],
    library: Path,
) -> AlbumRecord | Unreplaceable | None:
    """Return the one album that blocks the import, or why it cannot be replaced.

    None means that no album blocks the import. The album that the import replaces
    has every file in one folder inside the library.
    """
    blocking = {album.id: album for album in (*report.existing, *report.duplicates)}
    if not blocking:
        return None
    if len(blocking) > 1:
        paths = ", ".join(str(album.path) for album in blocking.values())
        count = len(blocking)
        return Unreplaceable(
            f"{count} library albums block it, and only one can be replaced: {paths}"
        )
    (album,) = blocking.values()
    folders = {item.path.parent for item in items_of(album.id)}
    blocked = f"{_blocked_by(report, album)}, which cannot be replaced, because"
    if len(folders) != 1:
        in_folders = plural(len(folders), "folder")
        return Unreplaceable(f"{blocked} its files are in {in_folders}")
    (folder,) = folders
    if not folder.is_relative_to(library) or folder == library:
        return Unreplaceable(f"{blocked} its folder is not a folder inside {library}")
    return album


def failure_reason(
    report: MatchReport, *, forced: bool, unreplaceable: Unreplaceable | None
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
    return None if unreplaceable is None else unreplaceable.reason


def _blocked_by(report: MatchReport, album: AlbumRecord) -> str:
    if album in report.existing:
        return f"the release is already in the library at {album.path}"
    return f"beets would skip it as a duplicate of {album.path}"
