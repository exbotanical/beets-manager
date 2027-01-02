from typing import TYPE_CHECKING

import pytest
import tomlkit

from beets_manager.interfaces.web.appearance.theme import (
    COLOURS,
    DEFAULT_THEME,
    STYLE,
    InvalidTheme,
    InvalidThemeError,
    Theme,
    applied_theme,
    load_themes,
    parse_theme,
)
from tests.interfaces.web.appearance.themes import (
    DARK,
    colours,
    dracula,
    write_theme,
)

if TYPE_CHECKING:
    from pathlib import Path

    from tests.interfaces.web.appearance.themes import ThemeTable


def _parse(theme: ThemeTable, theme_id: str = "dracula") -> Theme:
    return parse_theme(theme_id, tomlkit.dumps(theme))


def _without(table: dict[str, str], key: str) -> dict[str, str]:
    return {k: v for k, v in table.items() if k != key}


def test_a_theme_of_both_appearances_has_both_and_the_default_style() -> None:
    theme = _parse(dracula())
    assert (
        theme.name,
        theme.appearances,
        theme.colours["dark"]["bg"],
        theme.style,
        theme.warnings,
    ) == ("Dracula", ["light", "dark"], DARK, DEFAULT_THEME.style, ())


def test_a_theme_of_one_appearance_has_that_appearance_alone() -> None:
    theme = _parse({"name": "Dracula", "dark": colours(DARK)})
    assert (theme.appearances, list(theme.colours)) == (["dark"], ["dark"])


def test_a_style_key_replaces_the_default_s_and_the_others_stay() -> None:
    style = {"font_sans": "'Inter', sans-serif", "radius_1": "0"}
    theme = _parse({**dracula(), "style": style})
    assert theme.style == {**DEFAULT_THEME.style, **style}


def test_an_unknown_token_is_ignored_with_a_warning_whatever_its_value() -> None:
    dark = {**colours(DARK), "tone_pending": DARK, "tone_review": "not a colour"}
    theme = _parse({"name": "Dracula", "dark": dark})
    assert (sorted(theme.colours["dark"]) == sorted(colours(DARK)), theme.warnings) == (
        True,
        (
            "unknown token dark.tone_pending, ignored",
            "unknown token dark.tone_review, ignored",
        ),
    )


def test_an_optional_colour_is_kept_and_an_omitted_one_is_absent() -> None:
    dark = {**colours(DARK), "add_bg": "#50fa7b"}
    theme = _parse({"name": "Dracula", "dark": dark})
    assert (theme.colours["dark"].get("add_bg"), "del_bg" in theme.colours["dark"]) == (
        "#50fa7b",
        False,
    )


@pytest.mark.parametrize(
    "value",
    [
        "#abc",
        "#abcd",
        "#aabbcc",
        "#AABBCCDD",
        "rgb(255 0 0)",
        "rgb(255 0 0 / 50%)",
        "rgb(255, 0, 0)",
        "hsl(120deg 50% 50%)",
        "oklch(0.5 0.1 195 / 0.2)",
        "oklch(0.5 none 195)",
    ],
)
def test_each_form_of_a_css_colour_is_valid(value: str) -> None:
    theme = _parse({"name": "Dracula", "dark": colours(value)})
    assert theme.colours["dark"]["bg"] == value


@pytest.mark.parametrize(
    "theme",
    [
        {"name": "Dracula", "dark": _without(colours(DARK), "control_line")},
        {"name": "Dracula"},
        {"dark": colours(DARK)},
        {"name": "", "dark": colours(DARK)},
        {**dracula(), "author": "someone"},
        {"name": "Dracula", "dark": {**colours(DARK), "bg": "red"}},
        {"name": "Dracula", "dark": {**colours(DARK), "bg": "#12"}},
        {"name": "Dracula", "dark": {**colours(DARK), "bg": "rgb(1 2)"}},
        {"name": "Dracula", "dark": {**colours(DARK), "bg": "#000; } body {"}},
        {"name": "Dracula", "dark": {**colours(DARK), "bg": "url(x)"}},
        {**dracula(), "style": {"radius_1": "7"}},
        {**dracula(), "style": {"label_case": "shout"}},
        {**dracula(), "style": {"font_sans": "Inter; } body {"}},
        {**dracula(), "style": {"accent": DARK}},
    ],
    ids=[
        "missing-required-token",
        "no-appearance",
        "no-name",
        "empty-name",
        "unknown-key",
        "colour-keyword",
        "short-hex",
        "two-components",
        "injection",
        "url",
        "radius-without-unit",
        "label-case",
        "font-injection",
        "unknown-style-key",
    ],
)
def test_an_invalid_theme_raises(theme: ThemeTable) -> None:
    with pytest.raises(InvalidThemeError):
        _ = _parse(theme)


@pytest.mark.parametrize("theme_id", ["Dracula", "-dracula", ".dracula", "default"])
def test_a_file_name_that_is_no_custom_theme_id_raises(theme_id: str) -> None:
    with pytest.raises(InvalidThemeError):
        _ = _parse(dracula(), theme_id)


def test_text_that_is_not_toml_raises() -> None:
    with pytest.raises(InvalidThemeError):
        _ = parse_theme("dracula", 'name = "Dracula"\n[dark\n')


def test_the_default_theme_sets_every_colour_in_both_appearances_and_every_style() -> (
    None
):
    assert (
        DEFAULT_THEME.id,
        [sorted(table) for table in DEFAULT_THEME.colours.values()],
        sorted(DEFAULT_THEME.style),
    ) == ("default", [sorted(COLOURS)] * 2, sorted(STYLE))


def test_a_missing_themes_folder_has_the_default_theme_alone(tmp_path: Path) -> None:
    assert load_themes(tmp_path / "themes") == [DEFAULT_THEME]


def test_the_themes_are_the_default_then_each_toml_file_by_id(tmp_path: Path) -> None:
    themes = tmp_path / "themes"
    _ = write_theme(themes, "nord", {"name": "Nord", "dark": colours(DARK)})
    _ = write_theme(themes, "dracula", dracula())
    _ = write_theme(themes, "broken", {"name": "Broken"})
    _ = (themes / "notes.txt").write_text("not a theme\n", encoding="utf-8")
    _ = (themes / "latin1.toml").write_bytes(b'name = "Caf\xe9"\n')
    loaded = load_themes(themes)
    assert [
        (t.id, isinstance(t, Theme), isinstance(t, InvalidTheme) and t.error != "")
        for t in loaded
    ] == [
        ("default", True, False),
        ("broken", False, True),
        ("dracula", True, False),
        ("latin1", False, True),
        ("nord", True, False),
    ]


@pytest.mark.parametrize(
    ("theme_id", "applied"),
    [("dracula", "dracula"), ("broken", "default"), ("missing", "default")],
)
def test_the_applied_theme_is_the_valid_one_of_the_id_or_the_default(
    tmp_path: Path, theme_id: str, applied: str
) -> None:
    _ = write_theme(tmp_path, "dracula", dracula())
    _ = write_theme(tmp_path, "broken", {"name": "Broken"})
    assert applied_theme(load_themes(tmp_path), theme_id).id == applied
