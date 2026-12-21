from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from beets_manager.actions.import_.sheet import with_errors

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.actions.import_.questions import Editor


class ManualSheets(Protocol):
    """The sheets that describe releases by hand, one per release, by release ID."""

    def release_id(self, files: Sequence[Path]) -> str:
        """Return the ID of the release whose audio files are ``files``."""
        ...

    def draft(self, release_id: str, files: Sequence[Path]) -> str:
        """Return the stored sheet of the release, or one filled in from its files."""
        ...

    def problems(self, text: str, tracks: int) -> tuple[str, ...]:
        """Return why ``text`` describes no release of ``tracks`` tracks, if so."""
        ...

    def store(self, release_id: str, text: str) -> None:
        """Replace the sheet of the release with ``text`` at once."""
        ...


@dataclass(frozen=True, slots=True)
class ManualDescriber:
    """Has a release described in its sheet, edited again until it is valid."""

    sheets: ManualSheets
    editor: Editor

    def describe(self, files: Sequence[Path]) -> str:
        """Store the accepted sheet of the release of ``files``; return its ID."""
        release_id = self.sheets.release_id(files)
        text = self.sheets.draft(release_id, files)
        while True:
            text = self.editor.edit(text)
            problems = self.sheets.problems(text, len(files))
            if not problems:
                break
            text = with_errors(text, problems)
        self.sheets.store(release_id, with_errors(text, ()))
        self.editor.finish()
        return release_id
