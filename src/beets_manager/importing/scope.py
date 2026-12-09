from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from beets_manager.releases.release import Release


@dataclass(frozen=True, slots=True)
class RunScope:
    """The releases that one import selected, and the library albums it imported.

    Planning, the import, and the share step act on these alone; ``albums`` holds
    the library folder of each album that the import imported.
    """

    releases: tuple[Release, ...]
    albums: tuple[Path, ...] = ()

    def imported(self, albums: Iterable[Path]) -> Self:
        return replace(self, albums=tuple(albums))
