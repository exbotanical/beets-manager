import hashlib
import json
from collections import deque
from dataclasses import dataclass, field
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING

from pydantic import ValidationError

from beets_manager.core.plan.component import DamagedCache, Gone, Job, Lost, Upstream
from beets_manager.core.plan.plan import Blocked, NotRun, Plan, Skipped, passed
from beets_manager.core.plan.store import Damaged, Entry

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from music_manager_runtime.signals import ShutdownController

    from beets_manager.core.plan.component import (
        Component,
        Loss,
        Result,
        Spec,
        Store,
    )
    from beets_manager.core.plan.plan import State
    from beets_manager.core.plan.store import ResultStore
    from beets_manager.core.releases.release import Release


@dataclass(slots=True)
class _Record:
    """What the runner knows of one release while it plans it."""

    release: Release
    fingerprint: str
    # The cached entries of each store, as read and as written since.
    entries: dict[Store, dict[str, Entry]]
    # The cached result of each known component, as read.
    cached: dict[str, Result]
    states: dict[str, State] = field(default_factory=dict[str, "State"])
    lost: Loss | None = None


class ComponentRunner:
    """Plans releases: runs each component that has no fresh cached result.

    Components run in an order where each follows its dependencies; one whose
    dependency did not pass is blocked. A cached result is fresh while its
    component's version, the release's fingerprint, and the results of its
    dependencies are what they were. Each release streams through the components,
    so that a component that takes its jobs one at a time hands each release on
    as soon as it is done.
    """

    def __init__(
        self,
        components: Sequence[Component],
        stores: Mapping[Store, ResultStore],
        shutdown: ShutdownController,
    ) -> None:
        self._components: tuple[Component, ...] = _ordered(components)
        self._stores: Mapping[Store, ResultStore] = stores
        self._shutdown: ShutdownController = shutdown

    @property
    def specs(self) -> tuple[Spec, ...]:
        return tuple(component.spec for component in self._components)

    def with_dependents(self, names: Collection[str]) -> frozenset[str]:
        """Return ``names`` and each component that depends on them, at any depth.

        Empty ``names`` name every component.
        """
        if not names:
            return frozenset(spec.name for spec in self.specs)
        found = set(names)
        # Each spec follows its dependencies, so one pass finds every dependent.
        for spec in self.specs:
            if found.intersection(spec.dependencies):
                found.add(spec.name)
        return frozenset(found)

    def plans(self, releases: Iterable[Release]) -> Iterator[Plan | Skipped]:
        """Yield each release's plan from the cache alone, running nothing."""
        for release in releases:
            record = self._load(release)
            if isinstance(record, Skipped):
                yield record
                continue
            for spec in self.specs:
                blocker = _blocker(spec, record)
                cached = _cached(spec, record) if blocker is None else None
                record.states[spec.name] = (
                    Blocked(blocker) if blocker is not None else cached or NotRun()
                )
            yield self._plan(record)

    def run(
        self, releases: Iterable[Release], rerun: Collection[str] = ()
    ) -> Iterator[Plan | Skipped]:
        """Yield each release's plan once every component has judged it.

        ``rerun`` names components that run again even when a fresh result is
        cached. A release whose folder vanishes, or whose cache file is damaged,
        is yielded as skipped.
        """
        records = self._records(releases)
        for component in self._components:
            records = self._stage(component, records, rerun)
        for record in records:
            if record.lost is not None:
                yield Skipped(record.release.path, record.lost)
            else:
                yield self._plan(record)

    def _records(self, releases: Iterable[Release]) -> Iterator[_Record]:
        for release in releases:
            record = self._load(release)
            if isinstance(record, Skipped):
                yield _Record(release, "", {}, {}, lost=record.reason)
            else:
                yield record

    def _stage(
        self, component: Component, records: Iterator[_Record], rerun: Collection[str]
    ) -> Iterator[_Record]:
        spec = component.spec
        ready: deque[_Record] = deque()
        waiting: dict[str, _Record] = {}

        def jobs() -> Iterator[Job]:
            for record in records:
                state = self._state(spec, record, rerun)
                if state is None:
                    waiting[str(record.release.path)] = record
                    yield Job(record.release, self._upstream(spec, record))
                else:
                    record.states[spec.name] = state
                    ready.append(record)

        for outcome in component.run(jobs()):
            yield from _drain(ready)
            record = waiting.pop(str(outcome.release.path))
            if isinstance(outcome, Lost):
                record.lost = outcome.reason
            elif not record.release.path.is_dir():
                record.lost = Gone()
            else:
                record.states[spec.name] = outcome.result
                if outcome.durable:
                    self._save(spec, record, outcome.result)
            yield record
        # The component stopped before it took or answered every job.
        for record in [*waiting.values(), *records]:
            state = self._state(spec, record, rerun)
            record.states[spec.name] = NotRun() if state is None else state
            yield record
        yield from _drain(ready)

    def _state(
        self, spec: Spec, record: _Record, rerun: Collection[str]
    ) -> State | None:
        """Return the state of a component that need not run, else None."""
        if record.lost is not None:
            return NotRun()
        if (blocker := _blocker(spec, record)) is not None:
            return Blocked(blocker)
        cached = (
            None if spec.name in rerun or spec.always_runs else _cached(spec, record)
        )
        if cached is not None:
            return cached
        return NotRun() if self._shutdown.draining else None

    def _upstream(self, spec: Spec, record: _Record) -> Upstream:
        results: dict[str, Result] = {}
        for name in spec.dependencies:
            state = record.states[name]
            if isinstance(state, NotRun | Blocked):
                raise TypeError(state)
            results[name] = state
        return Upstream(results)

    def _save(self, spec: Spec, record: _Record, result: Result) -> None:
        entries = record.entries[spec.store]
        entries[spec.name] = Entry(
            version=spec.version,
            manifest=record.fingerprint,
            inputs=_inputs(spec, record),
            result=result.model_dump(mode="json"),
        )
        record.cached[spec.name] = result
        self._stores[spec.store].save(record.release.path, entries)

    def _load(self, release: Release) -> _Record | Skipped:
        entries: dict[Store, dict[str, Entry]] = {}
        for kind, store in self._stores.items():
            loaded = store.load(release.path)
            if isinstance(loaded, Damaged):
                return _damaged(release, loaded.file)
            entries[kind] = loaded
        cached: dict[str, Result] = {}
        for spec in self.specs:
            entry = entries[spec.store].get(spec.name)
            # A result of another version is never reused, so it is not read.
            if entry is None or entry.version != spec.version:
                continue
            try:
                cached[spec.name] = spec.result.model_validate(entry.result)
            except ValidationError:
                return _damaged(release, self._stores[spec.store].path(release.path))
        return _Record(release, release.fingerprint(), entries, cached)

    def _plan(self, record: _Record) -> Plan:
        stale = any(
            isinstance(record.states[spec.name], NotRun)
            and (entry := record.entries[spec.store].get(spec.name)) is not None
            and entry.manifest != record.fingerprint
            for spec in self.specs
        )
        states = {spec.name: record.states[spec.name] for spec in self.specs}
        return Plan(record.release, self.specs, states, stale)


def _ordered(components: Sequence[Component]) -> tuple[Component, ...]:
    """Order ``components`` so that each follows its dependencies, else as given."""
    by_name = {component.spec.name: component for component in components}
    graph: dict[str, tuple[str, ...]] = {}
    for name, component in by_name.items():
        if missing := [d for d in component.spec.dependencies if d not in by_name]:
            message = f"{name} depends on {', '.join(missing)}, which is not run"
            raise ValueError(message)
        graph[name] = component.spec.dependencies
    sorter = TopologicalSorter(graph)
    try:
        sorter.prepare()
    except CycleError as error:
        message = f"the components depend on each other: {error.args[1]}"
        raise ValueError(message) from None
    ordered: list[str] = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready(), key=list(by_name).index)
        ordered.extend(ready)
        sorter.done(*ready)
    return tuple(by_name[name] for name in ordered)


def _blocker(spec: Spec, record: _Record) -> str | None:
    return next((d for d in spec.dependencies if not passed(record.states[d])), None)


def _cached(spec: Spec, record: _Record) -> Result | None:
    entry = record.entries[spec.store].get(spec.name)
    result = record.cached.get(spec.name)
    if (
        entry is None
        or result is None
        or entry.version != spec.version
        or entry.manifest != record.fingerprint
        or entry.inputs != _inputs(spec, record)
    ):
        return None
    return result


def _inputs(spec: Spec, record: _Record) -> str:
    """Return the fingerprint of the results that ``spec`` depends on."""
    results = {
        name: state.model_dump(mode="json")
        for name in spec.dependencies
        if not isinstance(state := record.states[name], NotRun | Blocked)
    }
    text = json.dumps(results, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _damaged(release: Release, file: Path) -> Skipped:
    return Skipped(release.path, DamagedCache(file))


def _drain(ready: deque[_Record]) -> Iterator[_Record]:
    while ready:
        yield ready.popleft()
