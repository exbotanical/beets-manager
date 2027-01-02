import threading
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

import tomlkit
from music_manager_runtime.fs import atomic_write
from tomlkit.exceptions import TOMLKitError

if TYPE_CHECKING:
    from pathlib import Path

    from tomlkit import TOMLDocument

THEME_KEY = "theme"
MODE_KEY = "mode"


class AppearanceMode(StrEnum):
    """Which appearance of a theme applies: the system's preference, light, or dark."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


@dataclass(frozen=True, slots=True)
class Selection:
    """The theme and the mode of the selection file; None where it sets none."""

    theme: str | None
    mode: AppearanceMode | None


class SelectionFile:
    """The selected theme and mode, in a TOML file that other programs may write.

    A file that cannot be read, or a key whose value is invalid, selects nothing. A
    write keeps the file's other keys and replaces the file atomically.
    """

    def __init__(self, path: Path) -> None:
        self.path: Path = path
        self._lock: threading.Lock = threading.Lock()

    def read(self) -> Selection:
        table = self._document().unwrap()
        theme = table.get(THEME_KEY)
        mode = table.get(MODE_KEY)
        return Selection(
            theme if isinstance(theme, str) else None,
            AppearanceMode(mode)
            if isinstance(mode, str) and mode in AppearanceMode
            else None,
        )

    def write(self, theme: str | None, mode: AppearanceMode | None) -> None:
        """Set ``theme`` and ``mode`` in the file; a None leaves its key as it is."""
        with self._lock:
            document = self._document()
            if theme is not None:
                document[THEME_KEY] = theme
            if mode is not None:
                document[MODE_KEY] = mode.value
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, tomlkit.dumps(document).encode())

    def _document(self) -> TOMLDocument:
        """Return the file's document, or an empty one when it cannot be read."""
        try:
            return tomlkit.parse(self.path.read_text(encoding="utf-8"))
        except OSError, UnicodeDecodeError, TOMLKitError:
            return tomlkit.document()


def selected_theme(selection: Selection, configured: str) -> str:
    """Return the ID of the selected theme, or ``configured`` when none is selected."""
    return configured if selection.theme is None else selection.theme
