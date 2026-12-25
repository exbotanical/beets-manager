from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.core.checks.checks import overridable
from beets_manager.core.plan.component import Result

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

    from beets_manager.core.plan.component import Loss, Spec
    from beets_manager.core.releases.release import Release


@dataclass(frozen=True, slots=True)
class NotRun:
    """No result fits the release as it is now."""


@dataclass(frozen=True, slots=True)
class Blocked:
    """A dependency, ``by``, did not pass, so the component was not run."""

    by: str


type State = Result | NotRun | Blocked


def passed(state: State) -> bool:
    return isinstance(state, Result) and state.passed


@dataclass(frozen=True, slots=True)
class Plan:
    """Every component's state for one release, in the order they run.

    ``stale`` tells that results recorded for an earlier state of the release's
    files have not been computed again.
    """

    release: Release
    specs: tuple[Spec, ...]
    states: Mapping[str, State]
    stale: bool

    def result[R: Result](self, model: type[R]) -> R | None:
        """Return the one result of type ``model``, if it was computed."""
        found = [state for state in self.states.values() if isinstance(state, model)]
        return found[0] if len(found) == 1 else None


@dataclass(frozen=True, slots=True)
class Skipped:
    """A release that has no plan in this run, and why."""

    path: Path
    reason: Loss


@dataclass(frozen=True, slots=True)
class Verdict:
    """Whether a plan may be imported.

    ``blocking`` names each component that stops it; ``overridden`` each failure
    that --skip-check accepts.
    """

    plan: Plan
    blocking: tuple[str, ...]
    overridden: tuple[str, ...]

    @property
    def accepted(self) -> bool:
        return not self.blocking


@dataclass(frozen=True, slots=True)
class Stopper:
    """A component that stops an import: one that ``failed``, or that did not run."""

    component: str
    failed: bool


@dataclass(frozen=True, slots=True)
class NotAccepted:
    """The components that stop a plan's import, in plan order."""

    stoppers: tuple[Stopper, ...]


def not_accepted(verdict: Verdict) -> NotAccepted:
    """Return each component that stops the import, except those that it blocks."""
    states = verdict.plan.states
    return NotAccepted(
        tuple(
            Stopper(name, failed=not isinstance(states[name], NotRun))
            for name in verdict.blocking
            if not isinstance(states[name], Blocked)
        )
    )


# Tells whether the failure of the component of this name is accepted.
type Skipping = Callable[[str], bool]


def skip_none(_name: str) -> bool:
    return False


def skip_all(_name: str) -> bool:
    return True


def judge(plan: Plan, *, skipping: Skipping) -> Verdict:
    """Accept a plan whose components all pass, or whose failures ``skipping`` takes.

    ``skipping`` accepts only the failures of skippable components that an
    override may accept; a component that did not run, or that a failed
    dependency blocked, always stops the import.
    """
    blocking: list[str] = []
    overridden: list[str] = []
    for spec in plan.specs:
        state = plan.states[spec.name]
        if passed(state):
            continue
        if (
            skipping(spec.name)
            and spec.skippable
            and overridable(spec.name)
            and isinstance(state, Result)
        ):
            overridden.append(spec.name)
        else:
            blocking.append(spec.name)
    return Verdict(plan, tuple(blocking), tuple(overridden))
