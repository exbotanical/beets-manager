import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.core.lookup.sources import Sources
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.models import RunView


@dataclass(frozen=True, slots=True)
class Override:
    """Accepts, or no longer accepts, the failures of one check of a release.

    An override of completeness has no justification.
    """

    release: str
    check: str
    enabled: bool
    justification: str


@dataclass(frozen=True, slots=True)
class Identify:
    """Plans a release again, matching it against the release that the ID names."""

    release: str
    release_id: str


@dataclass(frozen=True, slots=True)
class Choose:
    release: str
    category: str
    genres: tuple[str, ...]
    replace: bool
    include: bool = True


@dataclass(frozen=True, slots=True)
class CheckOverride:
    """Accepts, or no longer accepts, the failures of a check of ``releases``."""

    check: str
    enabled: bool
    justification: str
    releases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ChoiceChange:
    """A change to each release's choice; None and an empty tuple change nothing.

    ``remove_genres`` are removed by ``genre_key``, and the other genres are kept.
    """

    category: str | None = None
    add_genres: tuple[str, ...] = ()
    remove_genres: tuple[str, ...] = ()
    replace: bool | None = None
    include: bool | None = None


@dataclass(frozen=True, slots=True)
class Batch:
    """Changes several releases at once: their overrides, then their choices.

    ``change`` applies to the choice of each of ``chosen``.
    """

    chosen: tuple[str, ...]
    overrides: tuple[CheckOverride, ...]
    change: ChoiceChange

    @property
    def releases(self) -> tuple[str, ...]:
        """Every release that the batch changes, which Undo restores."""
        overridden = (r for override in self.overrides for r in override.releases)
        return tuple(dict.fromkeys((*self.chosen, *overridden)))


@dataclass(frozen=True, slots=True)
class Undo:
    """Restores each release of the last batch as it was before that batch."""


@dataclass(frozen=True, slots=True)
class AddGenre:
    """Offers a genre that neither the library nor the known genres have."""

    genre: str


@dataclass(frozen=True, slots=True)
class Submit:
    pass


@dataclass(frozen=True, slots=True)
class Cancel:
    pass


@dataclass(frozen=True, slots=True)
class Wake:
    """Has the worker look at the run's shutdown controller again."""


type Command = (
    Override | Identify | Choose | AddGenre | Batch | Undo | Submit | Cancel | Wake
)


class RunState:
    """The latest view of a run, which its worker publishes and requests read.

    ``version`` grows with each view published; ``releases`` are the run's
    releases by their IDs.
    """

    def __init__(self, view: RunView, releases: Mapping[str, Release]) -> None:
        self.releases: Mapping[str, Release] = releases
        self._lock: threading.Lock = threading.Lock()
        self._version: int = 0
        self._view: RunView = view
        self._sources: Sources | None = None

    def publish(self, view: RunView) -> None:
        with self._lock:
            self._version += 1
            self._view = view

    def snapshot(self) -> tuple[int, RunView]:
        with self._lock:
            return self._version, self._view

    def publish_sources(self, sources: Sources) -> None:
        with self._lock:
            self._sources = sources

    @property
    def sources(self) -> Sources | None:
        """Return the sources that beets loaded, once the run has started beets."""
        with self._lock:
            return self._sources
