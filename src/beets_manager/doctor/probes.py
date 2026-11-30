import tomllib
from dataclasses import dataclass
from enum import StrEnum
from importlib.metadata import version
from importlib.resources import files
from typing import TYPE_CHECKING, ClassVar, Protocol

from music_manager_runtime.config import FrozenModel
from music_manager_runtime.errors import AppError, LockHeldError
from music_manager_runtime.lock import Flock
from music_manager_runtime.processes import capture

from beets_manager.adapter.beets.compatibility import BeetsVersions
from beets_manager.checks.analyzers import old_signatures_notice, signature_age_days
from beets_manager.journal.journal import album_journals
from beets_manager.tools import Tool, programs, status_of

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping
    from pathlib import Path

    from music_manager_runtime.dependencies import DependencyReport, ExternalProgram
    from music_manager_runtime.processes import CommandRunner

    from beets_manager.config.model import Settings
    from beets_manager.dirs import BeetsManagerDirs
    from beets_manager.sharing.service import ShareService

TESTED_RESOURCE = "tested.toml"
BEETS = "beets"


class Status(StrEnum):
    OK = "ok"
    WARNING = "warning"
    FAILURE = "failure"


@dataclass(frozen=True, slots=True)
class ProbeResult:
    probe: str
    status: Status
    detail: str

    def render(self) -> str:
        return f"{self.status:<8} {self.probe}: {self.detail}"


class PassingRun(FrozenModel):
    """The versions of one run in which the integration tests passed.

    Each version is the part of the tool's version line that ``VERSION_QUERIES``
    keeps.
    """

    system: str
    date: str
    versions: dict[str, str]


class PassingRuns(FrozenModel):
    run: tuple[PassingRun, ...]


def passing_runs() -> tuple[PassingRun, ...]:
    text = files("beets_manager.doctor").joinpath(TESTED_RESOURCE).read_text()
    return PassingRuns.model_validate(tomllib.loads(text)).run


@dataclass(frozen=True, slots=True)
class DoctorServices:
    settings: Settings
    dirs: BeetsManagerDirs
    runner: CommandRunner
    programs: DependencyReport[Tool]
    tested: tuple[PassingRun, ...]
    # Opens the beets library, so a probe that needs none never opens it.
    share: Callable[[], ShareService]
    clock: Callable[[], float]


class Probe(Protocol):
    name: ClassVar[str]

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]: ...


@dataclass(frozen=True, slots=True)
class VersionQuery:
    """The part of a tool's version line that names it, and whether doctor needs it."""

    # Keeps the text before this separator; ClamAV appends its signature date.
    cut_at: str | None = None
    required: bool = True

    def name(self, line: str) -> str:
        return line if self.cut_at is None else line.partition(self.cut_at)[0]


VERSION_QUERIES: Mapping[Tool, VersionQuery] = {
    Tool.FFMPEG: VersionQuery(),
    Tool.FFPROBE: VersionQuery(),
    Tool.FLAC: VersionQuery(),
    Tool.FILE: VersionQuery(),
    Tool.CLAMSCAN: VersionQuery(cut_at="/"),
    Tool.CLAMDSCAN: VersionQuery(cut_at="/", required=False),
}


def doctor_programs() -> list[ExternalProgram[Tool]]:
    """Return the programs doctor inspects; the beet on PATH is optional."""
    required = [tool for tool, query in VERSION_QUERIES.items() if query.required]
    optional = [tool for tool, query in VERSION_QUERIES.items() if not query.required]
    return programs(required, [*optional, Tool.BEET])


class ToolVersionsProbe:
    """Compares each tool's version with those the integration tests passed on."""

    name: ClassVar[str] = "versions"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        yield self._judge(services, BEETS, f"{BEETS} {version(BEETS)}")
        for tool, query in VERSION_QUERIES.items():
            status = status_of(services.programs, tool)
            if status.problem is not None:
                yield ProbeResult(tool, Status(status.severity), status.problem)
            elif status.path is not None:
                line = _first_line(services, [status.path, *status.program.arguments])
                yield self._judge(services, tool, query.name(line))

    @staticmethod
    def _judge(services: DoctorServices, tool: str, current: str) -> ProbeResult:
        tested = {run.versions[tool] for run in services.tested if tool in run.versions}
        if current in tested:
            return ProbeResult(tool, Status.OK, current)
        shown = "; ".join(sorted(tested)) or "none"
        detail = f"{current}, untested (tested: {shown})"
        return ProbeResult(tool, Status.WARNING, detail)


class BeetsCompatibilityProbe:
    """Compares the bundled beets and the beet on PATH with the supported range."""

    name: ClassVar[str] = "compatibility"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        versions = BeetsVersions.of(services.programs)
        if versions.system.severity == "failure" or not versions.bundled_supported():
            status = Status.FAILURE
        elif versions.differ():
            status = Status.WARNING
        else:
            status = Status.OK
        yield ProbeResult(self.name, status, versions.describe())


class ClamdProbe:
    name: ClassVar[str] = "clamd"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        tools = services.programs.tools
        if tools.has(Tool.CLAMDSCAN):
            ping = capture(services.runner, [tools.path(Tool.CLAMDSCAN), "--ping", "1"])
            if ping.returncode == 0:
                yield ProbeResult(self.name, Status.OK, "clamd answers")
                return
        yield ProbeResult(
            self.name, Status.WARNING, "clamd does not answer; checks use clamscan"
        )


class SignaturesProbe:
    name: ClassVar[str] = "signatures"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        tools = services.programs.tools
        if not tools.has(Tool.CLAMSCAN):
            return
        line = _first_line(services, [tools.path(Tool.CLAMSCAN), "--version"])
        age = signature_age_days(line, services.clock())
        if age is None:
            yield ProbeResult(self.name, Status.WARNING, f"no date in {line!r}")
        elif age > services.settings.check.signature_max_age_days:
            yield ProbeResult(self.name, Status.WARNING, old_signatures_notice(age))
        else:
            yield ProbeResult(self.name, Status.OK, f"{age} days old")


class DirectoriesProbe:
    name: ClassVar[str] = "directories"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        paths = services.settings.paths
        wanted: dict[str, Path | None] = {
            "paths.downloads": paths.downloads,
            "paths.share": paths.share,
            "paths.replaced": paths.replaced,
            "the folder of paths.replaced_log": paths.replaced_log.parent,
            "beets.config_dir": services.settings.beets.config_dir,
        }
        missing = [
            f"{key} {path}"
            for key, path in wanted.items()
            if path is not None and not path.is_dir()
        ]
        for entry in missing:
            yield ProbeResult(self.name, Status.WARNING, f"missing: {entry}")
        if not missing:
            yield ProbeResult(self.name, Status.OK, "every configured folder exists")


class LockProbe:
    name: ClassVar[str] = "lock"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        path = services.dirs.lock_file
        try:
            with Flock(path, shared=False):
                pass
        except LockHeldError:
            detail = f"another beets-manager process holds {path}"
            yield ProbeResult(self.name, Status.WARNING, detail)
            return
        yield ProbeResult(self.name, Status.OK, f"{path} is free")


class JournalsProbe:
    name: ClassVar[str] = "journals"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        pending = album_journals(services.dirs.journals).pending()
        if not pending:
            yield ProbeResult(self.name, Status.OK, "no interrupted import")
            return
        for path in pending:
            detail = f"{path}: an interrupted import; import --apply settles it"
            yield ProbeResult(self.name, Status.WARNING, detail)


class ShareDriftProbe:
    name: ClassVar[str] = "share"

    def run(self, services: DoctorServices) -> Iterator[ProbeResult]:
        try:
            service = services.share()
            if not service.store.path.exists():
                yield ProbeResult(self.name, Status.OK, "no share rules")
                return
            plan = service.plan(service.rules())
            changes = service.links.reconcile(plan.wanted)
        except AppError as error:
            yield ProbeResult(self.name, Status.FAILURE, str(error))
            return
        if changes:
            detail = (
                f"{len(changes)} link changes pending; run beets-manager share sync"
            )
            yield ProbeResult(self.name, Status.WARNING, detail)
        else:
            yield ProbeResult(self.name, Status.OK, "the share matches the rules")


PROBES: tuple[Probe, ...] = (
    ToolVersionsProbe(),
    BeetsCompatibilityProbe(),
    ClamdProbe(),
    SignaturesProbe(),
    DirectoriesProbe(),
    LockProbe(),
    JournalsProbe(),
    ShareDriftProbe(),
)


def _first_line(services: DoctorServices, argv: list[str]) -> str:
    output = capture(services.runner, argv).stdout.decode(errors="replace")
    return next(iter(output.splitlines()), "")
