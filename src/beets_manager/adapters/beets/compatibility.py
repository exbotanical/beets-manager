from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets import __version__ as beets_version
from music_manager_runtime.dependencies import inspect_programs
from packaging.version import Version

from beets_manager.common.errors import BeetsVersionError
from beets_manager.common.tools import DISTRIBUTION, Tool, programs, status_of

if TYPE_CHECKING:
    from collections.abc import Callable

    from music_manager_runtime.dependencies import DependencyReport, ProgramStatus
    from music_manager_runtime.processes import CommandRunner
    from packaging.specifiers import SpecifierSet

ABSENT = "absent"


@dataclass(frozen=True, slots=True)
class BeetsVersions:
    """The bundled beets, the beet on PATH as inspected, and the versions supported."""

    supported: SpecifierSet
    bundled: str
    system: ProgramStatus[Tool]

    @classmethod
    def of(cls, report: DependencyReport[Tool]) -> BeetsVersions:
        system = status_of(report, Tool.BEET)
        return cls(system.program.supported, beets_version, system)

    def bundled_supported(self) -> bool:
        return self.supported.contains(self.bundled)

    def differ(self) -> bool:
        found = self.system.version
        return found is not None and found != Version(self.bundled)

    def describe(self) -> str:
        return (
            f"bundled beets {self.bundled}, system beets {self._system()}, "
            f"supported {self.supported}"
        )

    def _system(self) -> str:
        if self.system.version is not None:
            return str(self.system.version)
        if self.system.path is None:
            return ABSENT
        return self.system.problem or ABSENT


@dataclass(frozen=True, slots=True)
class BeetsGuard:
    """Refuses to open a library while either beets is outside the supported range.

    The system beet is the one ``search_path`` resolves.
    """

    runner: CommandRunner
    search_path: str | None
    warn: Callable[[str], None]

    def ensure(self) -> None:
        report = inspect_programs(
            programs((), [Tool.BEET]), self.runner, self.search_path
        )
        _ = report.ensure()
        versions = BeetsVersions.of(report)
        if not versions.bundled_supported():
            message = (
                f"outside the beets versions {DISTRIBUTION} supports "
                f"({versions.supported}): the bundled beets {versions.bundled}; "
                "the library stays closed"
            )
            raise BeetsVersionError(message)
        if versions.differ():
            notice = (
                f"the system beets {versions.system.version} differs from the bundled "
                f"beets {versions.bundled}"
            )
            self.warn(notice)
