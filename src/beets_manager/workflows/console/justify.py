from dataclasses import dataclass
from typing import TYPE_CHECKING

from music_manager_runtime.errors import UsageError

from beets_manager.core.checks.overrides import single_line

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.actions.import_.questions import Prompter
    from beets_manager.workflows.context import AppContext

NEEDS_REASON = "--skip-check needs --reason TEXT without a terminal on standard input"
EMPTY_REASON = "--reason needs a justification that is not empty"
BLANK_ANSWER = "  a justification cannot be blank"


@dataclass(frozen=True, slots=True)
class Justifier:
    """Asks why a check's failures are overridden, unless one reason was given.

    Enter accepts the suggested justification and typed text replaces it; a
    blank answer is asked again.
    """

    prompter: Prompter
    say: Callable[[str], None]
    reason: str | None = None

    def justify(self, folder: Path, check: str, suggested: str) -> str:
        if self.reason is not None:
            return self.reason
        self.say(f"\n{folder}\n  overriding the failures of {check}")
        while True:
            answer = self.prompter.ask(f"  justification [{suggested}]: ")
            if not answer:
                return suggested
            if text := single_line(answer):
                return text
            self.say(BLANK_ANSWER)


def justifier(
    context: AppContext, reason: str | None, *, overriding: bool
) -> Justifier:
    """Return the justifier of a command whose ``--skip-check`` is ``overriding``.

    Without a terminal, an overriding command needs ``reason``.
    """
    if reason is not None and not single_line(reason):
        raise UsageError(EMPTY_REASON)
    if overriding and reason is None and not context.stdin.isatty():
        raise UsageError(NEEDS_REASON)
    given = None if reason is None else single_line(reason)
    return Justifier(context.prompter(), context.notify_detail, given)
