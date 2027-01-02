import re
from dataclasses import dataclass
from importlib.resources import files
from typing import TYPE_CHECKING, Literal

from music_manager_runtime.config import parse_toml
from music_manager_runtime.errors import ConfigError

from beets_manager.core.config.model import THEME_ID_PATTERN

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from music_manager_runtime.config import TomlTable, TomlValue

type ThemeAppearance = Literal["light", "dark"]

DEFAULT_ID = "default"
APPEARANCES: tuple[ThemeAppearance, ...] = ("light", "dark")
REQUIRED_COLOURS = (
    "bg",
    "surface",
    "surface_2",
    "surface_3",
    "line",
    "line_strong",
    "text",
    "text_2",
    "text_3",
    "accent",
    "accent_text",
    "accent_ink",
    "accent_weak",
    "ok",
    "ok_weak",
    "warn",
    "warn_weak",
    "danger",
    "danger_weak",
    "focus",
    "shadow",
    "control_line",
)
# The stylesheet derives each of these from a required colour when a theme omits it.
OPTIONAL_COLOURS = (
    "add_bg",
    "add_ink",
    "del_bg",
    "del_ink",
    "chg_bg",
    "chg_ink",
    "meter_track",
    "meter_fill",
    "skeleton",
    "skeleton_hi",
)
COLOURS = (*REQUIRED_COLOURS, *OPTIONAL_COLOURS)

_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?"
_COMPONENT = rf"(?:{_NUMBER}(?:%|deg|rad|grad|turn)?|none)"
_SPACED = rf"{_COMPONENT}(?:\s+{_COMPONENT}){{2}}(?:\s*/\s*{_COMPONENT})?"
_COMMAS = rf"{_COMPONENT}(?:\s*,\s*{_COMPONENT}){{2}}(?:\s*,\s*{_COMPONENT})?"
_HEX = r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})"
_FUNCTION = rf"(?:rgb|hsl|oklch)\(\s*(?:{_SPACED}|{_COMMAS})\s*\)"
_COLOUR = re.compile(f"{_HEX}|{_FUNCTION}")
_FAMILY = (
    r"""(?:'[^'\\\n]*'|"[^"\\\n]*"|[A-Za-z_-][\w-]*(?:\s+[A-Za-z_-][\w-]*)*"""
    r"|var\(--[a-z][a-z0-9-]*\))"
)
_FONTS = (re.compile(rf"{_FAMILY}(?:\s*,\s*{_FAMILY})*"), "a CSS font family list")
_RADIUS = (re.compile(rf"0|{_NUMBER}(?:px|rem|em|%)"), "a CSS length")
_CASE = (
    re.compile(
        "none|capitalize|uppercase|lowercase|full-width|full-size-kana|math-auto"
    ),
    "a CSS text-transform value",
)
_TRACKING = (
    re.compile(rf"normal|0|{_NUMBER}(?:px|rem|em)"),
    "a CSS letter-spacing value",
)
# Each [style] key, the pattern of its values, and what the pattern describes.
STYLE: Mapping[str, tuple[re.Pattern[str], str]] = {
    "font_sans": _FONTS,
    "font_mono": _FONTS,
    "font_display": _FONTS,
    "font_readout": _FONTS,
    "radius_1": _RADIUS,
    "radius_2": _RADIUS,
    "label_case": _CASE,
    "label_tracking": _TRACKING,
}
_TOP_KEYS = frozenset({"name", *APPEARANCES, "style"})
_PACKAGE = "beets_manager.interfaces.web.appearance"


class InvalidThemeError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Theme:
    """A theme: its colours by appearance, and its style, in which no key is missing.

    ``warnings`` names each key of an appearance table that is no colour of
    ``COLOURS``, which the theme ignores.
    """

    id: str
    name: str
    colours: Mapping[ThemeAppearance, Mapping[str, str]]
    style: Mapping[str, str]
    warnings: tuple[str, ...] = ()

    @property
    def appearances(self) -> list[ThemeAppearance]:
        return [appearance for appearance in APPEARANCES if appearance in self.colours]


@dataclass(frozen=True, slots=True)
class InvalidTheme:
    """A file of the themes folder that is no valid theme, and why."""

    id: str
    error: str


def parse_theme(theme_id: str, text: str) -> Theme:
    """Return the custom theme ``theme_id`` that the TOML ``text`` describes.

    Each [style] key that the theme omits has the default theme's value. Raises
    InvalidThemeError with every problem of the ID and the text.
    """
    if re.fullmatch(THEME_ID_PATTERN, theme_id) is None:
        message = (
            "the file name is not a theme ID: lowercase letters, digits, _, and -,"
            " starting with a letter or a digit"
        )
        raise InvalidThemeError(message)
    if theme_id == DEFAULT_ID:
        message = "default is the ID of the built-in theme"
        raise InvalidThemeError(message)
    return _theme(theme_id, text, DEFAULT_THEME.style)


def load_themes(directory: Path) -> list[Theme | InvalidTheme]:
    """Return the default theme, then each *.toml file of ``directory`` by ID.

    A directory that cannot be listed has no custom themes.
    """
    try:
        paths = sorted(path for path in directory.iterdir() if path.suffix == ".toml")
    except OSError:
        paths = []
    return [DEFAULT_THEME, *(_load(path) for path in paths)]


def applied_theme(themes: list[Theme | InvalidTheme], theme_id: str) -> Theme:
    """Return the valid theme ``theme_id`` of ``themes``, or the default theme."""
    found = (t for t in themes if isinstance(t, Theme) and t.id == theme_id)
    return next(found, DEFAULT_THEME)


def _load(path: Path) -> Theme | InvalidTheme:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        return InvalidTheme(path.stem, error.strerror or str(error))
    except UnicodeDecodeError:
        return InvalidTheme(path.stem, "the file is not UTF-8 text")
    try:
        return parse_theme(path.stem, text)
    except InvalidThemeError as error:
        return InvalidTheme(path.stem, str(error))


def _theme(theme_id: str, text: str, style_defaults: Mapping[str, str]) -> Theme:
    try:
        document = parse_toml(text, theme_id)
    except ConfigError as error:
        raise InvalidThemeError(str(error)) from None
    name = document.get("name")
    tables: dict[ThemeAppearance, TomlValue] = {
        a: document[a] for a in APPEARANCES if a in document
    }
    style = document.get("style", {})
    problems = [
        *(f"unknown key {key}" for key in document if key not in _TOP_KEYS),
        *_name_problems(name),
        *_appearance_problems(tables),
        *(p for a, t in tables.items() for p in _colour_problems(a, t)),
        *_style_problems(style),
    ]
    if problems or not isinstance(name, str) or not isinstance(style, dict):
        raise InvalidThemeError("; ".join(problems))
    colours: dict[ThemeAppearance, Mapping[str, str]] = {
        a: _strings(t, COLOURS) for a, t in tables.items() if isinstance(t, dict)
    }
    styled = {**style_defaults, **_strings(style, tuple(STYLE))}
    warnings = tuple(w for a, t in tables.items() for w in _unknown_colours(a, t))
    return Theme(theme_id, name, colours, styled, warnings)


def _strings(table: TomlTable, keys: tuple[str, ...]) -> dict[str, str]:
    """Return the values of ``keys`` in ``table``, in the order of ``keys``."""
    return {key: str(table[key]).strip() for key in keys if key in table}


def _name_problems(name: object) -> list[str]:
    if name is None:
        return ["missing name"]
    if not isinstance(name, str) or not name.strip():
        return ["name: not a non-empty string"]
    return []


def _appearance_problems(tables: dict[ThemeAppearance, TomlValue]) -> list[str]:
    if not tables:
        return ["neither [light] nor [dark] is present"]
    return [f"{a}: not a table" for a, t in tables.items() if not isinstance(t, dict)]


def _colour_problems(appearance: str, table: TomlValue) -> list[str]:
    if not isinstance(table, dict):
        return []
    missing = [key for key in REQUIRED_COLOURS if key not in table]
    return [
        *([f"{appearance}: missing {', '.join(missing)}"] if missing else []),
        *(
            f"{appearance}.{key}: not a CSS colour"
            for key, value in table.items()
            if key in COLOURS and not _matches(_COLOUR, value)
        ),
    ]


def _unknown_colours(appearance: str, table: TomlValue) -> list[str]:
    if not isinstance(table, dict):
        return []
    return [
        f"unknown token {appearance}.{k}, ignored" for k in table if k not in COLOURS
    ]


def _style_problems(style: TomlValue) -> list[str]:
    if not isinstance(style, dict):
        return ["style: not a table"]
    return [
        f"unknown key style.{key}"
        if key not in STYLE
        else f"style.{key}: not {STYLE[key][1]}"
        for key, value in style.items()
        if key not in STYLE or not _matches(STYLE[key][0], value)
    ]


def _matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and pattern.fullmatch(value.strip()) is not None


def _default_theme() -> Theme:
    text = files(_PACKAGE).joinpath("default.toml").read_text(encoding="utf-8")
    return _theme(DEFAULT_ID, text, {})


DEFAULT_THEME = _default_theme()
