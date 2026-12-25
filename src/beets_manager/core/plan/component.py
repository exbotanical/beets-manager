from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from music_manager_runtime.config import FrozenModel

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping
    from pathlib import Path

    from beets_manager.core.releases.release import Release


class Status(StrEnum):
    PASSED = "pass"
    FAILED = "fail"


class Result(FrozenModel):
    """A component's verdict on one release; each component adds what it found."""

    status: Status

    @property
    def passed(self) -> bool:
        return self.status is Status.PASSED


class Store(StrEnum):
    """The cache that keeps a component's results."""

    CHECKS = "checks"
    LOOKUPS = "lookups"


@dataclass(frozen=True, slots=True)
class Spec:
    """What the runner knows of a component: its cache key and its place in order.

    ``version`` changes whenever the component would judge the same release
    differently; ``dependencies`` name the components that must pass first. A
    component that ``always_runs`` runs again in each run, since what it judges,
    such as the library, changes apart from the release; a plan from the cache
    alone shows its last result.
    """

    name: str
    version: str
    store: Store
    result: type[Result]
    dependencies: tuple[str, ...] = ()
    # Whether --skip-check accepts a release despite this component's failure.
    skippable: bool = False
    always_runs: bool = False


@dataclass(frozen=True, slots=True)
class Upstream:
    """The results of the components that a component depends on."""

    results: Mapping[str, Result]

    def get[R: Result](self, model: type[R]) -> R:
        found = [
            result for result in self.results.values() if isinstance(result, model)
        ]
        if len(found) != 1:
            raise LookupError(model)
        return found[0]


@dataclass(frozen=True, slots=True)
class Job:
    release: Release
    upstream: Upstream


@dataclass(frozen=True, slots=True)
class Ran:
    """A component's result for one release.

    A result that is not ``durable``, such as one after a metadata source error, is
    not cached, so the next run tries again.
    """

    release: Release
    result: Result
    durable: bool = True


@dataclass(frozen=True, slots=True)
class Gone:
    """The release's folder no longer exists."""


@dataclass(frozen=True, slots=True)
class ChangedWhileChecked:
    """The release's files changed while they were checked."""


@dataclass(frozen=True, slots=True)
class DamagedCache:
    """The cache file of the release, ``file``, cannot be read."""

    file: Path


# Why a release has no plan.
type Loss = Gone | ChangedWhileChecked | DamagedCache


@dataclass(frozen=True, slots=True)
class Lost:
    """A release that a component could not judge, because it vanished or changed."""

    release: Release
    reason: Gone | ChangedWhileChecked


class Component(ABC):
    @property
    @abstractmethod
    def spec(self) -> Spec: ...

    @abstractmethod
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        """Yield one outcome for each job taken from ``jobs``, in any order.

        A component may take its jobs one at a time, and stop taking them early,
        such as when a signal stops the run.
        """
        ...
