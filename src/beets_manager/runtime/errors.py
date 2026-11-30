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


class BeetsVersionError(BeetsManagerError):
    """A beets installation is outside the declared beets versions."""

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


class LibraryError(BeetsManagerError):
    """The library cannot be read or does not hold what an operation expects."""


class RuleError(BeetsManagerError):
    """A share rule is malformed, rejected by the library, or matches no album."""


class RulesMissingError(RuleError):
    pass


class LinkCollisionError(BeetsManagerError):
    pass


class ShareError(BeetsManagerError):
    pass


class PlanError(BeetsManagerError):
    """A saved import plan is absent or fails validation."""


class ImportVerificationError(BeetsManagerError):
    """An imported album differs from its plan."""


class JournalError(BeetsManagerError):
    """A journal record before the last one cannot be read."""


class PlanMismatchError(BeetsManagerError):
    """A folder no longer matches its plan, or its files fail the checks now."""


class NoAnswerError(BeetsManagerError):
    """Standard input ended before a question was answered."""
