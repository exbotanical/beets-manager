from enum import IntEnum
from typing import ClassVar


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2
    INTERRUPTED = 130
    TERMINATED = 143


class BeetsManagerError(Exception):
    exit_code: ClassVar[ExitCode] = ExitCode.FAILURE


class UsageError(BeetsManagerError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class ConfigError(BeetsManagerError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class MissingToolError(BeetsManagerError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class ToolError(BeetsManagerError):
    """An external tool exited with a status that reports its own failure."""

    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class LockHeldError(BeetsManagerError):
    exit_code: ClassVar[ExitCode] = ExitCode.FAILURE


class AbortedError(BeetsManagerError):
    exit_code: ClassVar[ExitCode] = ExitCode.INTERRUPTED


class TerminatedError(AbortedError):
    exit_code: ClassVar[ExitCode] = ExitCode.TERMINATED
