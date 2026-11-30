from typing import ClassVar

from beets_manager.runtime.errors import AppError, ExitCode


class BeetsVersionError(AppError):
    """A beets installation is outside the declared beets versions."""

    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class ToolError(AppError):
    """An external tool exited with a status that reports its own failure."""

    exit_code: ClassVar[ExitCode] = ExitCode.USAGE


class LibraryError(AppError):
    """The library cannot be read or does not hold what an operation expects."""


class RuleError(AppError):
    """A share rule is malformed, rejected by the library, or matches no album."""


class RulesMissingError(RuleError):
    pass


class LinkCollisionError(AppError):
    pass


class ShareError(AppError):
    pass


class PlanError(AppError):
    """A saved import plan is absent or fails validation."""


class ImportVerificationError(AppError):
    """An imported album differs from its plan."""


class JournalError(AppError):
    """A journal record before the last one cannot be read."""


class PlanMismatchError(AppError):
    """A folder no longer matches its plan, or its files fail the checks now."""


class NoAnswerError(AppError):
    """Standard input ended before a question was answered."""
