from typing import TYPE_CHECKING

from rich.text import Text

from beets_manager.common.errors import NoAnswerError

if TYPE_CHECKING:
    from rich.console import Console


class ConsolePrompter:
    """Asks on the notices console and reads each answer from standard input.

    The console prints a ``Text`` as written: no markup, emoji, or highlighting
    applies to the brackets of a prompt or to the folder names inside it.
    """

    def __init__(self, console: Console) -> None:
        self._console: Console = console

    def ask(self, prompt: str) -> str:
        try:
            return self._console.input(Text(prompt))
        except EOFError:
            message = "no answer"
            raise NoAnswerError(message) from None
