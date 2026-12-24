from typing import TYPE_CHECKING

import pytest

from beets_manager.core.config.model import Appearance, Theme
from beets_manager.interfaces.web.models import (
    AppearanceView,
    JobState,
    PrimedGenres,
    SettingsRefused,
    SettingsSaved,
    SettingsView,
)
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.albums import release
from tests.interfaces.web.harness import WebHarness

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from beets_manager.interfaces.web.services import Services
    from tests.beets_env import BeetsEnv

COMMENT = "# The user's own note.\n"
PLUGINS = {"path": ["beets", "disabled_plugins"], "value": ["chroma", "lastgenre"]}
DRUMMING = release("rel-drumming", "Steve Reich", "Drumming", ["Part I", "Part II"])


@pytest.fixture
def web(beets_env: BeetsEnv, tmp_path: Path) -> WebHarness:
    denied = tmp_path / "denied-genres.txt"
    _ = denied.write_text("Electronica\n", encoding="utf-8")
    web = WebHarness(beets_env, tmp_path, f'vocabulary.denied_genres = "{denied}"')
    text = web.config_file.read_text(encoding="utf-8")
    _ = web.config_file.write_text(COMMENT + text, encoding="utf-8")
    return web


def _put(web: WebHarness, services: Services, edit: Mapping[str, object]) -> int:
    with web.client(services) as client:
        return client.put("/api/settings", json={"edits": [edit]}).status_code


def test_the_settings_carry_the_schema_and_the_user_s_values(web: WebHarness) -> None:
    with web.client(web.services()) as client:
        view = SettingsView.model_validate_json(client.get("/api/settings").content)
    properties = view.settings_schema["properties"]
    vocabulary = view.user["vocabulary"]
    assert (
        isinstance(properties, dict) and "web" in properties,
        isinstance(vocabulary, dict) and vocabulary["denied_genres"],
    ) == (True, str(web.root / "denied-genres.txt"))


@pytest.mark.parametrize(
    ("edit", "restart"),
    [
        ({"path": ["check", "max_damaged_frames"], "value": 10}, False),
        (PLUGINS, True),
    ],
    ids=["check", "beets"],
)
def test_a_save_keeps_the_file_s_comments_and_restarts_for_beets(
    web: WebHarness, edit: Mapping[str, object], *, restart: bool
) -> None:
    services = web.services()
    with web.client(services) as client:
        response = client.put("/api/settings", json={"edits": [edit]})
    saved = SettingsSaved.model_validate_json(response.content)
    text = web.config_file.read_text(encoding="utf-8")
    assert (saved.restart, web.control.restarted, text.startswith(COMMENT)) == (
        restart,
        restart,
        True,
    )


def test_a_save_that_restarts_waits_until_every_job_has_ended(web: WebHarness) -> None:
    folder = web.folder("one", DRUMMING)
    services = web.services()
    (job,) = web.start(services, [folder])
    before = web.config_file.read_bytes()
    # Leaving the client closes the queue, which cancels the job.
    refused = _put(web, services, PLUGINS)
    unchanged = web.config_file.read_bytes() == before
    saved = _put(web, services, PLUGINS)
    assert (refused, unchanged, job.state, saved) == (
        409,
        True,
        JobState.CANCELLED,
        200,
    )


@pytest.mark.parametrize(
    ("edit", "problems"),
    [
        (
            {"path": ["check", "max_damaged_frames"], "value": -1},
            [["check", "max_damaged_frames"]],
        ),
        ({"path": ["web", "theme"], "value": "material"}, [["web", "theme"]]),
        (
            {"path": ["paths", "ignore"], "value": ["~", "relative"]},
            [["paths", "ignore", 1]],
        ),
        ({"path": ["web", "folder", "deeper"], "value": 1}, []),
    ],
    ids=["number", "theme", "list-item", "value-as-table"],
)
def test_an_invalid_value_is_refused_at_its_key_and_changes_nothing(
    web: WebHarness, edit: Mapping[str, object], problems: list[list[str | int]]
) -> None:
    before = web.config_file.read_bytes()
    with web.client(web.services()) as client:
        response = client.put("/api/settings", json={"edits": [edit]})
    refused = SettingsRefused.model_validate_json(response.content)
    assert (
        response.status_code,
        [problem.path for problem in refused.problems],
        refused.detail != "",
        web.config_file.read_bytes(),
    ) == (422, problems, True, before)


@pytest.mark.parametrize(
    ("saves", "expected"),
    [
        ([], AppearanceView(theme=Theme.STUDIO, appearance=Appearance.SYSTEM_DEFAULT)),
        (
            [
                [
                    {"path": ["web", "theme"], "value": "liner_notes"},
                    {"path": ["web", "appearance"], "value": "dark"},
                ]
            ],
            AppearanceView(theme=Theme.LINER_NOTES, appearance=Appearance.DARK),
        ),
    ],
    ids=["default", "edited"],
)
def test_the_appearance_is_the_config_s(
    web: WebHarness,
    saves: list[list[Mapping[str, object]]],
    expected: AppearanceView,
) -> None:
    with web.client(web.services()) as client:
        responses = [
            client.put("/api/settings", json={"edits": edits}) for edits in saves
        ]
        appearance = AppearanceView.model_validate_json(
            client.get("/api/appearance").content
        )
    saved = [
        (response.status_code, SettingsSaved.model_validate_json(response.content))
        for response in responses
    ]
    assert (saved, appearance) == (
        [(200, SettingsSaved(restart=False))] * len(saves),
        expected,
    )


def test_the_settings_schema_offers_each_theme_and_appearance(web: WebHarness) -> None:
    with web.client(web.services()) as client:
        view = SettingsView.model_validate_json(client.get("/api/settings").content)
    definitions = view.settings_schema["$defs"]
    assert isinstance(definitions, dict)
    theme = definitions["Theme"]
    appearance = definitions["Appearance"]
    assert isinstance(theme, dict)
    assert isinstance(appearance, dict)
    assert (theme["enum"], appearance["enum"]) == (
        ["studio", "liner_notes", "instrument_panel"],
        ["light", "dark", "system_default"],
    )


def test_priming_adds_the_library_s_genres_that_are_not_denied(
    web: WebHarness,
) -> None:
    _ = web.env.add_album(
        AlbumSpec(
            "Steve Reich",
            "Drumming",
            web.env.music / "Steve Reich/Drumming",
            genres=("Minimalism", "Electronica"),
        )
    )
    with web.client(web.services()) as client:
        response = client.post("/api/settings/known-genres", json={})
    primed = PrimedGenres.model_validate_json(response.content)
    assert primed.added == ["Minimalism"]
