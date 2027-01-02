from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.appearance.selection import (
    AppearanceMode,
    Selection,
    SelectionFile,
    selected_theme,
)

if TYPE_CHECKING:
    from pathlib import Path


def _file(tmp_path: Path, text: str | None) -> SelectionFile:
    path = tmp_path / "state" / "appearance.toml"
    if text is not None:
        path.parent.mkdir()
        _ = path.write_text(text, encoding="utf-8")
    return SelectionFile(path)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (None, Selection(None, None)),
        (
            'theme = "dracula"\nmode = "dark"\n',
            Selection("dracula", AppearanceMode.DARK),
        ),
        ('mode = "light"\n', Selection(None, AppearanceMode.LIGHT)),
        ('theme = "dracula"\nmode = "dim"\n', Selection("dracula", None)),
        ("theme = 3\n", Selection(None, None)),
        ('theme = "dracula\n', Selection(None, None)),
    ],
    ids=["missing", "both", "mode", "invalid-mode", "theme-not-text", "not-toml"],
)
def test_the_selection_is_each_valid_key_of_the_file(
    tmp_path: Path, text: str | None, expected: Selection
) -> None:
    assert _file(tmp_path, text).read() == expected


@pytest.mark.parametrize(
    ("selection", "expected"),
    [(Selection("dracula", None), "dracula"), (Selection(None, None), "nord")],
    ids=["selected", "configured"],
)
def test_a_selected_theme_wins_over_the_configured_one(
    selection: Selection, expected: str
) -> None:
    assert selected_theme(selection, "nord") == expected


def test_a_write_creates_the_file_with_the_given_keys(tmp_path: Path) -> None:
    selection = _file(tmp_path, None)
    selection.write("dracula", None)
    assert selection.read() == Selection("dracula", None)


def test_a_write_keeps_the_other_keys_and_comments(tmp_path: Path) -> None:
    text = '# Written by hand.\ntheme = "nord"\nmode = "light"\nfont = "large"\n'
    selection = _file(tmp_path, text)
    selection.write(None, AppearanceMode.DARK)
    assert selection.path.read_text(encoding="utf-8") == (
        '# Written by hand.\ntheme = "nord"\nmode = "dark"\nfont = "large"\n'
    )


def test_a_write_replaces_a_file_that_is_not_toml(tmp_path: Path) -> None:
    selection = _file(tmp_path, 'theme = "nord\n')
    selection.write("dracula", AppearanceMode.SYSTEM)
    assert selection.read() == Selection("dracula", AppearanceMode.SYSTEM)
