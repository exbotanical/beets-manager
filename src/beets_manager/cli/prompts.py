from typing import TYPE_CHECKING

from beets_manager.runtime.errors import NoAnswerError

if TYPE_CHECKING:
    from rich.console import Console


class ConsolePrompter:
    """Asks on the notices console and reads each answer from standard input."""

    def __init__(self, console: Console) -> None:
        self._console: Console = console

    def ask(self, prompt: str) -> str:
        try:
            return self._console.input(prompt, markup=False, emoji=False)
        except EOFError:
            message = "no answer"
            raise NoAnswerError(message) from None
