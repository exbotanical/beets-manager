from enum import IntEnum
from typing import ClassVar


class ExitCode(IntEnum):
    OK = 0
    FAILURE = 1
    USAGE = 2
    INTERRUPTED = 130
    TERMINATED = 143


class AppError(Exception):
    exit_code: ClassVar[ExitCode] = ExitCode.FAILURE


class UsageError(AppError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class ConfigError(AppError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class MissingToolError(AppError):
    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class LockHeldError(AppError):
    exit_code: ClassVar[ExitCode] = ExitCode.FAILURE


class AbortedError(AppError):
    exit_code: ClassVar[ExitCode] = ExitCode.INTERRUPTED


class TerminatedError(AbortedError):
    exit_code: ClassVar[ExitCode] = ExitCode.TERMINATED
