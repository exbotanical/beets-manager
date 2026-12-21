from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from beets_manager.core.releases.release import Release


@dataclass(frozen=True, slots=True)
class RunScope:
    """The releases that one import selected, and the library albums it changed.

    Planning, the import, and the share step act on these alone; ``albums`` holds
    the library folder of each album that the import imported, and ``removed``
    the library folder of each album that it removed from the library.
    """

    releases: tuple[Release, ...]
    albums: tuple[Path, ...] = ()
    removed: tuple[Path, ...] = ()

    def imported(self, albums: Iterable[Path], removed: Iterable[Path]) -> Self:
        return replace(self, albums=tuple(albums), removed=tuple(removed))
