from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, override

import tomlkit

from beets_manager.common.errors import NoAnswerError
from beets_manager.common.text import label

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

SHEET_PROMPT = "edit "


class Tty:
    """A standard input that is a terminal."""

    def isatty(self) -> bool:
        return True


class Pipe(Tty):
    @override
    def isatty(self) -> bool:
        return False


@dataclass
class EditingPrompter:
    """Answers as ``ScriptedPrompter`` does, and edits the sheet at its prompt.

    At the sheet's prompt it saves the next edit into the file that the prompt
    names, None leaving the file as it is, and answers with Enter; once the edits
    run out, it answers q. ``seen`` is the file's text at each of those prompts.
    """

    answers: list[str]
    edits: list[str | None]
    # Runs at each of the sheet's prompts, as a person may change files meanwhile.
    meanwhile: Callable[[], None] = lambda: None
    prompts: list[str] = field(default_factory=list[str])
    seen: list[str] = field(default_factory=list[str])

    def ask(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if prompt.startswith(SHEET_PROMPT):
            return self._edit(sheet_path(prompt))
        if not self.answers:
            raise NoAnswerError(prompt)
        return self.answers.pop(0)

    def _edit(self, path: Path) -> str:
        self.meanwhile()
        self.seen.append(path.read_text())
        if not self.edits:
            return "q"
        edit = self.edits.pop(0)
        if edit is not None:
            _ = path.write_text(edit)
        return ""


def sheet_path(prompt: str) -> Path:
    """Return the file that the sheet's prompt names."""
    return Path(prompt.removeprefix(SHEET_PROMPT).partition(", save it")[0])


def sheet(*albums: tuple[Path, str, Sequence[str] | str]) -> str:
    """Return an import sheet that sets each folder's category and genres.

    It names each folder by its label, as the sheet that the import writes does.
    """
    document = tomlkit.document()
    tables = tomlkit.aot()
    for folder, category, genres in albums:
        table = tomlkit.table()
        _ = table.add("folder", label(folder))
        _ = table.add("category", category)
        _ = table.add("genres", genres if isinstance(genres, str) else list(genres))
        tables.insert(len(tables), table)
    _ = document.add("album", tables)
    return tomlkit.dumps(document)
