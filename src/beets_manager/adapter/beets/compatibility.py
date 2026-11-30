import re
import tempfile
from dataclasses import dataclass
from importlib.metadata import requires
from pathlib import Path
from typing import TYPE_CHECKING

from beets import __version__ as beets_version
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from beets_manager.errors import BeetsVersionError, ToolError
from beets_manager.runtime.processes import capture
from beets_manager.tools import Tool

if TYPE_CHECKING:
    from collections.abc import Callable

    from packaging.specifiers import SpecifierSet

    from beets_manager.runtime.processes import CommandRunner, ToolSet

DISTRIBUTION = "beets-manager"
BEETS = "beets"
COMPATIBILITY_TOOLS: frozenset[Tool] = frozenset({Tool.BEET})
VERSION_LINE = re.compile(r"^beets version (?P<version>\S+)$", re.MULTILINE)
VERSION_LIBRARY = "version.db"


def supported_beets() -> SpecifierSet:
    """Return the beets versions that the installed distribution requires."""
    for line in requires(DISTRIBUTION) or ():
        requirement = Requirement(line)
        if canonicalize_name(requirement.name) == BEETS:
            return requirement.specifier
    message = f"{DISTRIBUTION} declares no {BEETS} requirement"
    raise BeetsVersionError(message)


@dataclass(frozen=True, slots=True)
class BeetsVersions:
    supported: SpecifierSet
    bundled: str
    # The version of the beet on PATH; None when PATH has none.
    system: str | None

    def unsupported(self) -> list[str]:
        """Name each installation whose version ``supported`` excludes."""
        installations = {"bundled": self.bundled, "system": self.system}
        return [
            f"the {name} beets {found}"
            for name, found in installations.items()
            if found is not None and not self.supported.contains(found)
        ]

    def differ(self) -> bool:
        return self.system is not None and self.system != self.bundled

    def describe(self) -> str:
        system = self.system or "absent"
        return (
            f"bundled beets {self.bundled}, system beets {system}, "
            f"supported {self.supported}"
        )


@dataclass(frozen=True, slots=True)
class BeetsCompatibility:
    """Reads the versions of the bundled beets and of the beet on PATH."""

    runner: CommandRunner
    tools: ToolSet[Tool]

    def versions(self) -> BeetsVersions:
        return BeetsVersions(supported_beets(), beets_version, self._system_version())

    def _system_version(self) -> str | None:
        if not self.tools.has(Tool.BEET):
            return None
        beet = self.tools.path(Tool.BEET)
        # beet opens its library, and migrates it, before it runs any command, so
        # this command opens an empty library of its own.
        with tempfile.TemporaryDirectory(prefix="beets-manager-") as scratch:
            library = Path(scratch) / VERSION_LIBRARY
            completed = capture(
                self.runner, [beet, "--library", str(library), "version"]
            )
        found = VERSION_LINE.search(completed.stdout.decode(errors="replace"))
        if completed.returncode != 0 or found is None:
            message = f"{beet} version printed no beets version"
            raise ToolError(message)
        return found["version"]


@dataclass(frozen=True, slots=True)
class BeetsGuard:
    """Refuses to open a library while either beets is outside the supported range."""

    compatibility: BeetsCompatibility
    warn: Callable[[str], None]

    def ensure(self) -> None:
        versions = self.compatibility.versions()
        if unsupported := versions.unsupported():
            message = (
                f"outside the beets versions {DISTRIBUTION} supports "
                f"({versions.supported}): {', '.join(unsupported)}; "
                "the library stays closed"
            )
            raise BeetsVersionError(message)
        if versions.differ():
            notice = (
                f"the system beets {versions.system} differs from the bundled "
                f"beets {versions.bundled}"
            )
            self.warn(notice)
