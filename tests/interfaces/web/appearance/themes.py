from typing import TYPE_CHECKING

import tomlkit

from beets_manager.interfaces.web.appearance.theme import REQUIRED_COLOURS

if TYPE_CHECKING:
    from pathlib import Path

type ThemeTable = dict[str, str | dict[str, str]]

DARK = "#282a36"
LIGHT = "#f8f8f2"


def colours(value: str) -> dict[str, str]:
    """Return every required colour of an appearance, each ``value``."""
    return dict.fromkeys(REQUIRED_COLOURS, value)


def dracula() -> ThemeTable:
    """Return a valid theme of both appearances."""
    return {"name": "Dracula", "light": colours(LIGHT), "dark": colours(DARK)}


def write_theme(directory: Path, theme_id: str, theme: ThemeTable) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{theme_id}.toml"
    _ = path.write_text(tomlkit.dumps(theme), encoding="utf-8")
    return path
