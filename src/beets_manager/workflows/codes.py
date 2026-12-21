from enum import IntEnum
from typing import TYPE_CHECKING

from cyclopts import CycloptsError
from music_manager_runtime.cli import ExitCodes
from music_manager_runtime.errors import (
    AbortedError,
    AppError,
    ConfigError,
    DependencyError,
    MissingToolError,
    TerminatedError,
    UsageError,
)

from beets_manager.common.errors import BeetsVersionError, ToolError

if TYPE_CHECKING:
    from music_manager_runtime.signals import ShutdownController


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2
    # serve stopped so that its service manager starts it again (EX_TEMPFAIL).
    RESTART = 75
    INTERRUPTED = 130
    TERMINATED = 143


EXIT_CODES = ExitCodes(
    ok=ExitCode.OK,
    unexpected=ExitCode.FAILURE,
    errors={
        AppError: ExitCode.FAILURE,
        UsageError: ExitCode.USAGE,
        ConfigError: ExitCode.USAGE,
        MissingToolError: ExitCode.USAGE,
        DependencyError: ExitCode.USAGE,
        BeetsVersionError: ExitCode.USAGE,
        ToolError: ExitCode.USAGE,
        OSError: ExitCode.USAGE,
        CycloptsError: ExitCode.USAGE,
        AbortedError: ExitCode.INTERRUPTED,
        TerminatedError: ExitCode.TERMINATED,
        KeyboardInterrupt: ExitCode.INTERRUPTED,
    },
)


def stopped_code(shutdown: ShutdownController) -> ExitCode | None:
    """Return the exit code of the first shutdown signal received, if any."""
    stopped = shutdown.stop_error()
    return None if stopped is None else ExitCode(EXIT_CODES.code_for(stopped))
