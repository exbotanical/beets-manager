from dataclasses import dataclass, field
from typing import TYPE_CHECKING, override

from music_manager_runtime.fs import FileStamp
from music_manager_runtime.scan import ScannedFile

from beets_manager.plan.component import (
    Component,
    Lost,
    Ran,
    Result,
    Spec,
    Status,
    Store,
)
from beets_manager.releases.release import Release

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping
    from pathlib import Path

    from beets_manager.plan.component import Job


def release(path: Path, *names: str) -> Release:
    """Write each file of ``names`` under ``path``, and return them as a release."""
    for name in names or ("01.flac",):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (path / name).write_text(name)
    files = sorted(path.rglob("*.*"))
    return Release(path, tuple(ScannedFile(f, FileStamp.of(f)) for f in files))


@dataclass
class Counting(Component):
    """A component whose results give ``run`` as their reason, so a cached one shows.

    ``fails`` names the releases, by folder name, that it fails, and ``lost`` those
    that it loses and why; ``meanwhile`` runs on each release before its result.
    """

    name: str
    dependencies: tuple[str, ...] = ()
    version: str = "1"
    store: Store = Store.CHECKS
    skippable: bool = False
    fails: frozenset[str] = frozenset()
    durable: bool = True
    lost: Mapping[str, str] = field(default_factory=dict[str, str])
    meanwhile: Callable[[Release], None] = lambda _: None
    run_name: str = "first"

    @property
    @override
    def spec(self) -> Spec:
        return Spec(
            self.name,
            self.version,
            self.store,
            Result,
            self.dependencies,
            skippable=self.skippable,
        )

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        for job in jobs:
            name = job.release.path.name
            self.meanwhile(job.release)
            if name in self.lost:
                yield Lost(job.release, self.lost[name])
                continue
            status = Status.FAILED if name in self.fails else Status.PASSED
            result = Result(status=status, reason=self.run_name)
            yield Ran(job.release, result, durable=self.durable)
