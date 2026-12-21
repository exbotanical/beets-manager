import json
from typing import TYPE_CHECKING

import pytest
from beets import config
from music_manager_runtime.logs import RedactingFilter
from pydantic import BaseModel, TypeAdapter

from beets_manager.adapters.beets.importer import IMPORT_OVERLAY
from beets_manager.adapters.beets.runtime import NO_OVERLAY, Additions, BeetsRuntime
from beets_manager.core.config.model import BeetsSettings, LookupSettings
from beets_manager.core.lookup.sources import MANUAL, SOURCES, Sources
from tests.beets_env import BUNDLED_ONLY

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.adapters.beets.views import OverlayValue
    from tests.beets_env import BeetsEnv


def _restart(
    env: BeetsEnv, options: Mapping[str, object], overlay: Mapping[str, OverlayValue]
) -> None:
    """Add ``options`` to the beets configuration, then start beets with ``overlay``."""
    beets_config = env.root / "config.yaml"
    user = TypeAdapter(dict[str, object]).validate_json(beets_config.read_text())
    _ = beets_config.write_text(json.dumps({**user, **options}))
    settings = BeetsSettings(config_dir=env.root, disabled_plugins=())
    _ = BeetsRuntime.start(settings, RedactingFilter(), BUNDLED_ONLY, overlay)


def test_an_import_runs_no_lastgenre_stage_that_the_beets_config_enables(
    beets_env: BeetsEnv,
) -> None:
    _restart(beets_env, {"lastgenre": {"auto": True}}, IMPORT_OVERLAY)
    assert config["lastgenre"]["auto"].get(bool) is False


@pytest.mark.parametrize(("discogs", "expected"), [(None, 7), (2, 2)])
def test_the_options_of_the_sources_set_each_search_limit_and_genres(
    beets_env: BeetsEnv, discogs: int | None, expected: int
) -> None:
    lookup = LookupSettings(
        musicbrainz_search_limit=3,
        discogs_search_limit=discogs,
        stop_after_source_errors=2,
        group_release_limit=10,
    )
    options = {"musicbrainz": {"search_limit": 9}, "discogs": {"search_limit": 7}}
    _restart(beets_env, options, Sources.of(SOURCES).options(lookup))
    assert (
        config["musicbrainz"]["search_limit"].get(int),
        config["discogs"]["search_limit"].get(int),
        config["musicbrainz"]["genres"].get(bool),
    ) == (3, expected, True)


class _UserPlugins(BaseModel):
    plugins: list[str]


def test_only_beets_manager_loads_the_manual_plugin(beets_env: BeetsEnv) -> None:
    beets_config = beets_env.root / "config.yaml"
    before = beets_config.read_bytes()
    settings = BeetsSettings(config_dir=beets_env.root, disabled_plugins=())
    runtime = BeetsRuntime.start(
        settings,
        RedactingFilter(),
        BUNDLED_ONLY,
        NO_OVERLAY,
        Additions(plugins=(MANUAL.name,)),
    )
    user = _UserPlugins.model_validate_json(before)
    assert (
        MANUAL.name in user.plugins,
        beets_config.read_bytes() == before,
        config["plugins"].as_str_seq(),
        MANUAL.name in runtime.loaded_plugins(),
    ) == (False, True, [*user.plugins, MANUAL.name], True)
