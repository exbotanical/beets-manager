import json
from typing import TYPE_CHECKING

import pytest
from beets import config
from music_manager_runtime.logs import RedactingFilter
from pydantic import TypeAdapter

from beets_manager.adapter.beets.importer import IMPORT_OVERLAY
from beets_manager.adapter.beets.runtime import BeetsRuntime, lookup_overlay
from beets_manager.config.model import BeetsSettings, LookupSettings
from tests.beets_env import BUNDLED_ONLY

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.adapter.beets.views import OverlayValue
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


def test_the_musicbrainz_source_gives_each_release_its_genres(
    beets_env: BeetsEnv,
) -> None:
    del beets_env
    assert config["musicbrainz"]["genres"].get(bool) is True


def test_an_import_runs_no_lastgenre_stage_that_the_beets_config_enables(
    beets_env: BeetsEnv,
) -> None:
    _restart(beets_env, {"lastgenre": {"auto": True}}, IMPORT_OVERLAY)
    assert config["lastgenre"]["auto"].get(bool) is False


@pytest.mark.parametrize(("discogs", "expected"), [(None, 7), (2, 2)])
def test_the_lookup_overlay_sets_each_source_s_search_limit(
    beets_env: BeetsEnv, discogs: int | None, expected: int
) -> None:
    lookup = LookupSettings(
        musicbrainz=True,
        musicbrainz_search_limit=3,
        discogs_search_limit=discogs,
        stop_after_musicbrainz_errors=2,
    )
    options = {"musicbrainz": {"search_limit": 9}, "discogs": {"search_limit": 7}}
    _restart(beets_env, options, lookup_overlay(lookup))
    assert (
        config["musicbrainz"]["search_limit"].get(int),
        config["discogs"]["search_limit"].get(int),
    ) == (3, expected)
