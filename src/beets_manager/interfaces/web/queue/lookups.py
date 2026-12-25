import tempfile
import threading
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, override

from beets_manager.adapters.beets.sources import BeetsCatalog
from beets_manager.core.plan.component import Component
from beets_manager.core.plan.components.lookups import Lookup
from beets_manager.workflows.library import scratch_library

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterable, Iterator, Sequence

    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.core.lookup.sources import Sources
    from beets_manager.core.plan.component import Job, Lost, Ran, Spec
    from beets_manager.workflows.context import AppContext


class LookupLane:
    """Runs the lookups of the queue's jobs one at a time, on a scratch library.

    The matcher keeps each match for its preview, and beets' metadata sources and
    configuration are shared by the process, so one lookup runs at a time. The
    scratch library is a copy of the live one, copied again once ``imports``
    counts an import since the copy.
    """

    def __init__(
        self,
        runtime: BeetsRuntime,
        sources: Sources,
        context: Callable[[], AppContext],
        imports: Callable[[], int],
    ) -> None:
        self._runtime: BeetsRuntime = runtime
        self._sources: Sources = sources
        self._context: Callable[[], AppContext] = context
        self._imports: Callable[[], int] = imports
        self._lock: threading.Lock = threading.Lock()
        self._copies: ExitStack = ExitStack()
        self._lookup: tuple[int, Lookup] | None = None

    @contextmanager
    def held(self) -> Generator[Lookup]:
        """Hold the lane, and return the lookup that the holder alone uses."""
        with self._lock:
            yield self.lookup()

    def lookup(self) -> Lookup:
        """Return the lookup of the current scratch copy; the caller holds the lane."""
        imports = self._imports()
        current = self._lookup
        if current is not None and current[0] == imports:
            return current[1]
        self._copies.close()
        scratch = self._copies.enter_context(
            tempfile.TemporaryDirectory(prefix="beets-manager-")
        )
        with self._context() as context:
            library, matcher = scratch_library(
                context, self._runtime, Path(scratch), self._sources
            )
        _ = self._copies.callback(library.close)
        lookup = Lookup(library, matcher, BeetsCatalog())
        self._lookup = (imports, lookup)
        return lookup

    def serialized(
        self, components: Sequence[Component], waiting: Callable[[], None]
    ) -> list[Component]:
        """Return ``components``, each of which holds the lane while it runs.

        ``waiting`` hears each component's wait for the lane.
        """
        return [_Serialized(component, self, waiting) for component in components]

    def close(self) -> None:
        with self._lock:
            self._copies.close()
            self._lookup = None


@dataclass(frozen=True, slots=True)
class _Serialized(Component):
    """Runs ``inner`` on its jobs while holding the lane.

    The jobs are taken first, so that the components before this one, which
    produce them, run outside the lane.
    """

    inner: Component
    lane: LookupLane
    waiting: Callable[[], None]

    @property
    @override
    def spec(self) -> Spec:
        return self.inner.spec

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        listed = list(jobs)
        if not listed:
            return
        self.waiting()
        with self.lane.held():
            yield from self.inner.run(listed)
