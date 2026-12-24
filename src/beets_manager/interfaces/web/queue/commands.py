from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CheckOverride:
    """Accepts, or no longer accepts, the failures of a check of ``jobs``."""

    check: str
    enabled: bool
    justification: str
    jobs: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ChoiceChange:
    """A change to each job's choice; None and an empty tuple change nothing.

    ``remove_genres`` are removed by ``genre_key``, and the other genres are kept;
    ``add_genres`` follow them, in order.
    """

    category: str | None = None
    add_genres: tuple[str, ...] = ()
    remove_genres: tuple[str, ...] = ()
    replace: bool | None = None


@dataclass(frozen=True, slots=True)
class Batch:
    """Changes several jobs at once: their overrides, then their choices.

    ``change`` applies to the choice of each of ``chosen``.
    """

    chosen: tuple[str, ...]
    overrides: tuple[CheckOverride, ...]
    change: ChoiceChange

    @property
    def jobs(self) -> tuple[str, ...]:
        """Every job that the batch changes, which Undo restores."""
        overridden = (job for override in self.overrides for job in override.jobs)
        return tuple(dict.fromkeys((*self.chosen, *overridden)))
