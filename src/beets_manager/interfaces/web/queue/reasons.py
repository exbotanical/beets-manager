from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from beets_manager.actions.import_.admission import Refusal
    from beets_manager.actions.import_.questions import Declined
    from beets_manager.core.library.backend import ImportSkip


@dataclass(frozen=True, slots=True)
class Locked:
    """Another beets-manager import has the library's lock."""


@dataclass(frozen=True, slots=True)
class Closing:
    """The server is stopping."""


@dataclass(frozen=True, slots=True)
class Interrupted:
    """The server stopped before the import began."""


@dataclass(frozen=True, slots=True)
class JobError:
    """Planning or importing the job raised an error; ``message`` is its text."""

    message: str


# Why a job waits, or ended as it did.
type JobReason = (
    Refusal | Declined | ImportSkip | Locked | Closing | Interrupted | JobError
)
