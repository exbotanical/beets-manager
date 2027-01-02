from typing import TYPE_CHECKING

import pytest

from beets_manager.interfaces.web.appearance.selection import AppearanceMode
from beets_manager.interfaces.web.models import AppearanceView, ThemeView
from tests.interfaces.web.appearance.themes import DARK, colours, dracula, write_theme
from tests.interfaces.web.harness import WebHarness

if TYPE_CHECKING:
    from pathlib import Path

    from fastapi.testclient import TestClient

    from tests.beets_env import BeetsEnv

CSS = "/api/appearance/theme.css"
DEFAULT_VIEW = ThemeView(
    id="default",
    name="Default",
    appearances=["light", "dark"],
    valid=True,
    error=None,
    warnings=[],
)


def _web(beets_env: BeetsEnv, tmp_path: Path, *config: str) -> WebHarness:
    web = WebHarness(beets_env, tmp_path, *config)
    themes = web.harness.dirs.themes
    _ = write_theme(themes, "dracula", dracula())
    nord = {**colours(DARK), "tone_pending": DARK}
    _ = write_theme(themes, "nord", {"name": "Nord", "dark": nord})
    _ = write_theme(themes, "broken", {"name": "Broken"})
    return web


def _appearance(client: TestClient) -> AppearanceView:
    return AppearanceView.model_validate_json(client.get("/api/appearance").content)


def _select(web: WebHarness, text: str) -> None:
    path = web.harness.dirs.appearance_selection
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def test_the_appearance_lists_the_default_first_then_each_custom_theme(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = _web(beets_env, tmp_path)
    with web.client(web.services()) as client:
        view = _appearance(client)
    assert (view.theme, view.mode, [t.id for t in view.themes], view.themes[0]) == (
        "default",
        AppearanceMode.SYSTEM,
        ["default", "broken", "dracula", "nord"],
        DEFAULT_VIEW,
    )
    assert [
        (t.valid, t.appearances, t.error is None, t.warnings) for t in view.themes[1:]
    ] == [
        (False, [], False, []),
        (True, ["light", "dark"], True, []),
        (True, ["dark"], True, ["unknown token dark.tone_pending, ignored"]),
    ]


@pytest.mark.parametrize(
    ("config", "selection", "expected"),
    [
        ((), None, ("default", AppearanceMode.SYSTEM)),
        (('appearance.theme = "nord"',), None, ("nord", AppearanceMode.SYSTEM)),
        (
            ('appearance.theme = "nord"',),
            'theme = "dracula"\nmode = "dark"\n',
            ("dracula", AppearanceMode.DARK),
        ),
        (
            ('appearance.theme = "nord"',),
            'theme = "broken"\n',
            ("default", AppearanceMode.SYSTEM),
        ),
        (
            ('appearance.theme = "nord"',),
            'theme = "gone"\n',
            ("default", AppearanceMode.SYSTEM),
        ),
        (('appearance.theme = "gone"',), None, ("default", AppearanceMode.SYSTEM)),
    ],
    ids=[
        "defaults",
        "configured",
        "selected",
        "selected-invalid",
        "selected-missing",
        "configured-missing",
    ],
)
def test_the_selection_wins_over_the_config_and_a_bad_theme_gives_the_default(
    beets_env: BeetsEnv,
    tmp_path: Path,
    config: tuple[str, ...],
    selection: str | None,
    expected: tuple[str, AppearanceMode],
) -> None:
    web = _web(beets_env, tmp_path, *config)
    if selection is not None:
        _select(web, selection)
    with web.client(web.services()) as client:
        view = _appearance(client)
    assert (view.theme, view.mode) == expected


def test_the_themes_dir_replaces_the_config_directory_s_themes(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    own = tmp_path / "own"
    _ = write_theme(own, "solar", {"name": "Solar", "dark": colours(DARK)})
    web = _web(beets_env, tmp_path, f'appearance.themes_dir = "{own}"')
    with web.client(web.services()) as client:
        view = _appearance(client)
    assert [t.id for t in view.themes] == ["default", "solar"]


def test_a_put_writes_the_selection_and_answers_the_new_appearance(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = _web(beets_env, tmp_path)
    with web.client(web.services()) as client:
        themed = client.put("/api/appearance", json={"theme": "dracula"})
        moded = client.put("/api/appearance", json={"mode": "light"})
    answers = [
        (r.status_code, AppearanceView.model_validate_json(r.content))
        for r in (themed, moded)
    ]
    assert (
        [(status, view.theme, view.mode) for status, view in answers],
        web.harness.dirs.appearance_selection.read_text(encoding="utf-8"),
    ) == (
        [
            (200, "dracula", AppearanceMode.SYSTEM),
            (200, "dracula", AppearanceMode.LIGHT),
        ],
        'theme = "dracula"\nmode = "light"\n',
    )


@pytest.mark.parametrize(
    "body",
    [{"theme": "gone"}, {"theme": "broken"}, {"mode": "dim"}, {"colour": "red"}],
    ids=["unknown", "invalid", "mode", "unknown-key"],
)
def test_a_put_of_an_unselectable_theme_or_mode_is_refused_and_writes_nothing(
    beets_env: BeetsEnv, tmp_path: Path, body: dict[str, str]
) -> None:
    web = _web(beets_env, tmp_path)
    with web.client(web.services()) as client:
        response = client.put("/api/appearance", json=body)
    assert (
        response.status_code,
        web.harness.dirs.appearance_selection.exists(),
    ) == (422, False)


def test_the_stylesheet_is_the_applied_theme_s_and_is_revalidated(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = _web(beets_env, tmp_path)
    _select(web, 'theme = "nord"\n')
    with web.client(web.services()) as client:
        first = client.get(CSS)
        again = client.get(CSS, headers={"if-none-match": first.headers["etag"]})
    assert (
        first.status_code,
        first.headers["content-type"],
        first.headers["cache-control"],
        f"--bg: {DARK};" in first.text,
        ":root[data-appearance='light'], :root[data-appearance='dark']" in first.text,
        again.status_code,
    ) == (200, "text/css; charset=utf-8", "no-cache", True, True, 304)


def test_a_new_selection_changes_the_stylesheet_s_tag(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    web = _web(beets_env, tmp_path)
    with web.client(web.services()) as client:
        before = client.get(CSS).headers["etag"]
        _ = client.put("/api/appearance", json={"theme": "dracula"})
        after = client.get(CSS).headers["etag"]
    assert before != after
