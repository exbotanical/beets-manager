from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from beets_manager.common.text import plural

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.core.library.records import AlbumRecord

# The fields that an import sets from its sheet or its completeness, and that a
# rematch keeps: the release's own genres would replace those of the sheet.
KEPT_FIELDS = ("category", "genres", "missing", "missing_note")


@dataclass(frozen=True, slots=True)
class ReleaseChange:
    """The release that an album had, the one it gets, and how well that one fits."""

    before: str
    after: str
    similarity: float


@dataclass(frozen=True, slots=True)
class FileMove:
    source: Path
    destination: Path


@dataclass(frozen=True, slots=True)
class AlbumRematch:
    """What a rematch changes in one album, and why the album needs review, if so.

    ``sided`` is None when the album's release group could not be listed.
    ``review`` is empty when the album needs no review.
    """

    album: AlbumRecord
    sided_before: str
    sided: bool | None
    release: ReleaseChange | None = None
    moves: tuple[FileMove, ...] = ()
    review: str = ""

    @property
    def changed(self) -> bool:
        sided_set = self.sided is not None and self.sided_before != str(self.sided)
        return sided_set or self.release is not None or bool(self.moves)


class Rematcher(Protocol):
    def rematch(self, album_id: int, *, keep: bool, write: bool) -> AlbumRematch:
        """Set the album's ``sided`` field, and rematch it unless ``keep``.

        An album whose release has sides, of a group with releases without sides,
        is matched against those releases. Unless ``write``, no file changes;
        otherwise the changed files are written and moved to their new paths.
        """
        ...

    def rematch_to(
        self, album_id: int, release_id: str, *, write: bool
    ) -> AlbumRematch:
        """Rematch the album against the release, or release group, that ID names.

        The best release replaces the album's release at any similarity when it
        keeps the track listing; the album gets ``sided`` from that release's group.
        """
        ...


def listing_change(
    before: Sequence[Path],
    after: Sequence[Path],
    *,
    unmatched_files: int,
    unmatched_tracks: int,
) -> str | None:
    """Return how a release changes an album's track listing, or None.

    ``before`` and ``after`` list the album's files in track order on the album's
    release and on the new one. The listing changes when a file matches no track,
    a track matches no file, or the order differs.
    """
    if unmatched_files:
        verb = "matches" if unmatched_files == 1 else "match"
        return f"{plural(unmatched_files, 'file')} {verb} no track of the release"
    if unmatched_tracks:
        verb = "has" if unmatched_tracks == 1 else "have"
        return f"{plural(unmatched_tracks, 'track')} of the release {verb} no file"
    if list(before) != list(after):
        return "the release orders the tracks differently"
    return None
