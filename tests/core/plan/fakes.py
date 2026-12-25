from dataclasses import dataclass, field
from typing import TYPE_CHECKING, override

from music_manager_runtime.fs import FileStamp
from music_manager_runtime.metrics import MetricsRecorder
from music_manager_runtime.scan import ScannedFile

from beets_manager.core.checks.engine import CheckReport
from beets_manager.core.plan.component import (
    ChangedWhileChecked,
    Component,
    Gone,
    Lost,
    Ran,
    Result,
    Spec,
    Status,
    Store,
)
from beets_manager.core.releases.release import Release

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
    from pathlib import Path

    from beets_manager.core.checks.checks import Finding
    from beets_manager.core.plan.component import Job


def release(path: Path, *names: str) -> Release:
    """Write each file of ``names`` under ``path``, and return them as a release."""
    for name in names or ("01.flac",):
        (path / name).parent.mkdir(parents=True, exist_ok=True)
        _ = (path / name).write_text(name)
    files = sorted(path.rglob("*.*"))
    return Release(path, tuple(ScannedFile(f, FileStamp.of(f)) for f in files))


class RunResult(Result):
    """A result that names the run that computed it."""

    run: str


@dataclass
class Counting(Component):
    """A component whose results name the run that computed them, so a cached one shows.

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
    lost: Mapping[str, Gone | ChangedWhileChecked] = field(
        default_factory=dict[str, "Gone | ChangedWhileChecked"]
    )
    meanwhile: Callable[[Release], None] = lambda _: None
    run_name: str = "first"

    @property
    @override
    def spec(self) -> Spec:
        return Spec(
            self.name,
            self.version,
            self.store,
            RunResult,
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
            result = RunResult(status=status, run=self.run_name)
            yield Ran(job.release, result, durable=self.durable)


@dataclass
class FakeChecker:
    """Reports ``findings`` for the files it checks, as the check engine would.

    ``meanwhile`` runs before each check, and ``fail`` raises on the first one.
    """

    findings: Sequence[Finding] = ()
    measured: Mapping[str, frozenset[Path]] = field(
        default_factory=dict[str, "frozenset[Path]"]
    )
    meanwhile: Callable[[], None] = lambda: None
    fail: type[Exception] | None = None
    interrupted: bool = False
    checked: list[int] = field(default_factory=list[int])

    def check(self, files: Sequence[ScannedFile]) -> CheckReport:
        self.meanwhile()
        if self.fail is not None:
            error, self.fail = self.fail, None
            raise error
        self.checked.append(len(files))
        paths = {scanned.path for scanned in files}
        return CheckReport(
            findings=tuple(f for f in self.findings if f.path in paths),
            subjects=(),
            measured={
                name: frozenset(p for p in measured if p in paths)
                for name, measured in self.measured.items()
            },
            files=len(files),
            total_bytes=0,
            checked=len(files),
            cache_hits=0,
            cache_misses=0,
            duration_seconds=0,
            interrupted=self.interrupted,
            perf=MetricsRecorder(1).summary(),
        )
