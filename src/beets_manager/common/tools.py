import re
from dataclasses import replace
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import SCRATCH, ExternalProgram, declared_range
from packaging.specifiers import SpecifierSet

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from music_manager_runtime.dependencies import DependencyReport, ProgramStatus

DISTRIBUTION = "beets-manager"
BEETS = "beets"
VERSION_NUMBER = r"(?P<version>\d+(?:\.\d+)*)"
# A version number in each release's version line; every release is supported.
ANY_VERSION = SpecifierSet()


class Tool(StrEnum):
    ADB = "adb"
    BEET = "beet"
    CLAMDSCAN = "clamdscan"
    CLAMSCAN = "clamscan"
    FFMPEG = "ffmpeg"
    FFPROBE = "ffprobe"
    FILE = "file"
    FLAC = "flac"


@cache
def program_table() -> Mapping[Tool, ExternalProgram[Tool]]:
    """Return how each external program reports its version, and the versions run.

    The beet versions are the beets versions that the installed distribution
    requires, because beet migrates the library to its own version.
    """
    clamav = re.compile(rf"^ClamAV {VERSION_NUMBER}", re.MULTILINE)
    return {
        Tool.ADB: ExternalProgram(
            Tool.ADB,
            ("version",),
            re.compile(
                rf"^Android Debug Bridge version {VERSION_NUMBER}", re.MULTILINE
            ),
            ANY_VERSION,
        ),
        # beet opens its library, and migrates it, before it runs any command, so
        # this command opens an empty library of its own.
        Tool.BEET: ExternalProgram(
            Tool.BEET,
            ("--library", f"{SCRATCH}/version.db", "version"),
            re.compile(r"^beets version (?P<version>\S+)$", re.MULTILINE),
            declared_range(DISTRIBUTION, BEETS),
        ),
        Tool.CLAMDSCAN: ExternalProgram(
            Tool.CLAMDSCAN, ("--version",), clamav, ANY_VERSION
        ),
        Tool.CLAMSCAN: ExternalProgram(
            Tool.CLAMSCAN, ("--version",), clamav, ANY_VERSION
        ),
        Tool.FFMPEG: ExternalProgram(
            Tool.FFMPEG,
            ("-version",),
            re.compile(rf"^ffmpeg version n?{VERSION_NUMBER}", re.MULTILINE),
            ANY_VERSION,
        ),
        Tool.FFPROBE: ExternalProgram(
            Tool.FFPROBE,
            ("-version",),
            re.compile(rf"^ffprobe version n?{VERSION_NUMBER}", re.MULTILINE),
            ANY_VERSION,
        ),
        Tool.FILE: ExternalProgram(
            Tool.FILE,
            ("--version",),
            re.compile(rf"^file-{VERSION_NUMBER}", re.MULTILINE),
            ANY_VERSION,
        ),
        Tool.FLAC: ExternalProgram(
            Tool.FLAC,
            ("--version",),
            re.compile(rf"^flac {VERSION_NUMBER}", re.MULTILINE),
            ANY_VERSION,
        ),
    }


def programs(
    required: Iterable[Tool], optional: Iterable[Tool] = ()
) -> list[ExternalProgram[Tool]]:
    """Return the programs of the tools; an absent ``optional`` one fails no check."""
    table = program_table()
    wanted = {tool: replace(table[tool], required=False) for tool in optional}
    wanted.update({tool: table[tool] for tool in required})
    return [wanted[tool] for tool in sorted(wanted)]


def status_of(report: DependencyReport[Tool], tool: Tool) -> ProgramStatus[Tool]:
    return next(status for status in report.statuses if status.program.tool is tool)
