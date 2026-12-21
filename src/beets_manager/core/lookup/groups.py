import re
from dataclasses import dataclass
from enum import IntEnum
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from beets_manager.core.library.backend import SourceFailure
    from beets_manager.core.lookup.sources import MetadataSource

# The media that number tracks by side, as A1, B2, or C: the format names of
# MusicBrainz (musicbrainz.org/doc/Release/Format) and the major formats of
# Discogs, case folded and without a size such as 12".
SIDED_FORMATS = frozenset(
    {
        "4-track cartridge",
        "8-track cartridge",
        "acetate",
        "cartridge",
        "cassette",
        "dcc",
        "edison diamond disc",
        "edison disc",
        "elcaset",
        "flexi-disc",
        "hipac",
        "lathe cut",
        "microcassette",
        "pathé disc",
        "playtape",
        "reel-to-reel",
        "shellac",
        "vinyl",
    }
)
# The formats of born-digital releases, which a downloaded file most likely is.
DIGITAL_FORMATS = frozenset({"digital media", "file"})
# Discogs formats that only accompany the formats of the media they enclose.
CONTAINER_FORMATS = frozenset({"all media", "box set"})
SIZE_PREFIX = re.compile(r'^[\d.]+"\s*')
# The album and item field that is true when every release of the album's release
# group has sides; the beets path format reads it.
SIDED_FIELD = "sided"


@dataclass(frozen=True, slots=True)
class Version:
    """A release of a release group, and the format of each of its media."""

    release_id: str
    formats: tuple[str, ...]


class ReleaseGroups(Protocol):
    def versions(
        self, source: MetadataSource, group_id: str
    ) -> tuple[Version, ...] | SourceFailure:
        """Return the releases of the release group that ``source`` names by ID."""
        ...


@dataclass(frozen=True, slots=True)
class GroupLookup:
    """Lists release groups, and how many releases of a group beets scores."""

    groups: ReleaseGroups
    limit: int


def sided(versions: Sequence[Version]) -> bool:
    """Return whether every release of a group is on media that have sides.

    A release of no known format counts as one without sides.
    """
    return bool(versions) and all(has_sides(version) for version in versions)


def has_sides(version: Version) -> bool:
    """Return whether every medium of a release has sides."""
    return _rank(version) == _Rank.SIDED


def candidate_ids(versions: Iterable[Version], limit: int) -> tuple[str, ...]:
    """Return the IDs of at most ``limit`` releases of a group for beets to score.

    Born-digital releases come first, then those of other media without sides,
    then those with sides, each in the order the source lists them.
    """
    ranked = sorted(versions, key=_rank)
    return tuple(version.release_id for version in ranked[:limit])


def alternatives(
    versions: Iterable[Version], current: str, limit: int
) -> tuple[str, ...]:
    """Return the IDs of at most ``limit`` releases without sides, but ``current``.

    They come in the order of ``candidate_ids``.
    """
    others = (v for v in versions if v.release_id != current and not has_sides(v))
    return candidate_ids(others, limit)


class _Rank(IntEnum):
    DIGITAL = 0
    UNSIDED = 1
    SIDED = 2


def _rank(version: Version) -> _Rank:
    formats = {_format_name(name) for name in version.formats} - CONTAINER_FORMATS
    if formats & DIGITAL_FORMATS:
        return _Rank.DIGITAL
    if formats and formats <= SIDED_FORMATS:
        return _Rank.SIDED
    return _Rank.UNSIDED


def _format_name(name: str) -> str:
    return SIZE_PREFIX.sub("", name.strip().casefold())
