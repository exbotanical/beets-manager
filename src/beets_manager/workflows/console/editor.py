import os
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from music_manager_runtime.errors import UsageError

from beets_manager.common.errors import EditorError, NoAnswerError

if TYPE_CHECKING:
    from collections.abc import Callable

    from beets_manager.actions.import_.questions import Prompter

QUIT = "q"
NO_TERMINAL = (
    "import asks its questions and waits for Enter after the sheet is edited, so"
    " its standard input must be a terminal"
)


class Terminal(Protocol):
    def isatty(self) -> bool: ...


def ensure_terminal(stdin: Terminal) -> None:
    if not stdin.isatty():
        raise UsageError(NO_TERMINAL)


@dataclass
class FileEditor:
    """Writes the sheet to a new file in ``directory`` and waits for it to be edited.

    Each edit rewrites the same file, then waits for Enter; ``q`` stops instead.
    ``keep`` leaves the file in place once the sheet is accepted.
    """

    directory: Path
    prompter: Prompter
    say: Callable[[str], None]
    keep: bool
    path: Path | None = field(default=None, init=False)

    def edit(self, text: str) -> str:
        path = self._file()
        _ = path.write_text(text, encoding="utf-8")
        prompt = (
            f"edit {path}, save it, then press Enter; q then Enter imports nothing: "
        )
        try:
            answer = self.prompter.ask(prompt)
        except NoAnswerError:
            answer = QUIT
        if answer.strip().lower() == QUIT:
            message = f"imported nothing; the sheet stays at {path}"
            raise EditorError(message)
        return path.read_text(encoding="utf-8")

    def finish(self) -> None:
        """Remove the file of the accepted sheet, unless ``keep``."""
        if self.path is None:
            return
        if self.keep:
            self.say(f"the sheet stays at {self.path}")
            return
        self.path.unlink(missing_ok=True)
        self.say(f"removed the sheet {self.path}")

    def _file(self) -> Path:
        if self.path is None:
            self.directory.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).astimezone().strftime("%Y%m%dT%H%M%S")
            descriptor, name = tempfile.mkstemp(
                prefix=f"{stamp}-", suffix=".toml", dir=self.directory
            )
            os.close(descriptor)
            self.path = Path(name)
        return self.path
