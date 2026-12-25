import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, override

from music_manager_runtime.config import FrozenModel

from beets_manager.common.errors import ToolError
from beets_manager.common.stored_paths import StoredPath
from beets_manager.core.checks.checks import Severity
from beets_manager.core.checks.details import Detail
from beets_manager.core.checks.transcodes import within_transcode_share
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

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.core.checks.checks import Check, Finding
    from beets_manager.core.checks.engine import CheckReport
    from beets_manager.core.config.model import CheckSettings
    from beets_manager.core.plan.component import Job
    from beets_manager.core.releases.release import Release, ReleaseScanner

VERSION_DIGEST_LENGTH = 16
# The revision of CheckResult's fields, which every check component's version names.
RESULT_FORMAT = 3


class FileFinding(FrozenModel):
    """A finding of one check on one file, by the file's path in its release.

    ``key`` is the file's override key.
    """

    path: StoredPath
    detail: Detail
    severity: Severity
    key: str


@dataclass(frozen=True, slots=True)
class CheckFailure:
    """A check's first failing finding, and how many other files fail it."""

    first: FileFinding
    others: int


class CheckResult(Result):
    findings: tuple[FileFinding, ...] = ()

    def failure(self) -> CheckFailure | None:
        """Return the first failure among the findings, or None when none fails."""
        failures = [f for f in self.findings if f.severity is Severity.FAILURE]
        if not failures:
            return None
        first = failures[0]
        return CheckFailure(first, len({f.path for f in failures} - {first.path}))


type Inspected = tuple[Finding, ...] | Lost


class FileChecker(Protocol):
    def check(self, files: Sequence[ScannedFile]) -> CheckReport: ...


@dataclass(slots=True)
class Inspection:
    """Checks the files of releases once, for every check component that asks.

    A release whose folder vanishes or changes during the checks is lost; the
    other releases keep their findings. The cutoffs of a release within
    ``transcode_max_share`` of its measured lossless files are warnings.
    """

    engine: Callable[[], FileChecker]
    scanner: ReleaseScanner
    # Receive the files of each run before it, and its report after it.
    starting: Callable[[Sequence[ScannedFile]], None]
    report: Callable[[CheckReport], None]
    transcode_max_share: float
    _done: dict[Path, Inspected] = field(default_factory=dict[Path, Inspected])

    def inspect(self, releases: Sequence[Release]) -> dict[Path, Inspected] | None:
        """Return each release's findings; None when a signal stopped the checks."""
        pending = [release for release in releases if release.path not in self._done]
        while pending:
            try:
                findings = self._check(pending)
            except OSError, ToolError:
                lost = self._lost(pending)
                if not lost:
                    raise
                self._done.update(lost)
                pending = [r for r in pending if r.path not in lost]
                continue
            if findings is None:
                return None
            self._done.update(findings)
            pending = []
        return {release.path: self._done[release.path] for release in releases}

    def _check(self, releases: Sequence[Release]) -> dict[Path, Inspected] | None:
        files = [scanned for release in releases for scanned in release.files]
        self.starting(files)
        report = within_transcode_share(
            self.engine().check(files),
            [release.path for release in releases],
            self.transcode_max_share,
        )
        self.report(report)
        if report.interrupted:
            return None
        lost = self._lost(releases)
        inspected: dict[Path, Inspected] = {}
        for release in releases:
            path = release.path
            own = tuple(f for f in report.findings if f.path.is_relative_to(path))
            inspected[path] = lost.get(path, own)
        return inspected

    def _lost(self, releases: Sequence[Release]) -> dict[Path, Lost]:
        lost: dict[Path, Lost] = {}
        for release in releases:
            now = self.scanner.rescan(release)
            if now is None:
                lost[release.path] = Lost(release, Gone())
            elif now.fingerprint() != release.fingerprint():
                lost[release.path] = Lost(release, ChangedWhileChecked())
        return lost


def settings_digest(settings: CheckSettings) -> str:
    text = settings.model_dump_json()
    return hashlib.sha256(text.encode()).hexdigest()[:VERSION_DIGEST_LENGTH]


@dataclass(frozen=True, slots=True)
class CheckComponent(Component):
    """One check over every file of a release, as a component of its plan."""

    check: type[Check]
    settings: str
    inspection: Inspection

    @property
    @override
    def spec(self) -> Spec:
        return Spec(
            name=self.check.name,
            version=f"{RESULT_FORMAT}:{self.check.revision}:{self.settings}",
            store=Store.CHECKS,
            result=CheckResult,
            skippable=self.check.skippable,
        )

    @override
    def run(self, jobs: Iterable[Job]) -> Iterator[Ran | Lost]:
        listed = list(jobs)
        inspected = self.inspection.inspect([job.release for job in listed])
        if inspected is None:
            return
        for job in listed:
            outcome = inspected[job.release.path]
            if isinstance(outcome, Lost):
                yield outcome
            else:
                own = [f for f in outcome if f.check == self.check.name]
                yield Ran(job.release, check_result(job.release, own))


def check_result(release: Release, findings: Sequence[Finding]) -> CheckResult:
    """Fail when any of ``findings`` is a failure."""
    kept = tuple(
        FileFinding(
            path=f.path.relative_to(release.path),
            detail=f.detail,
            severity=f.severity,
            key=f.key,
        )
        for f in findings
    )
    failed = any(f.severity is Severity.FAILURE for f in kept)
    status = Status.FAILED if failed else Status.PASSED
    return CheckResult(status=status, findings=kept)
