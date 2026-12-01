import json
from typing import TYPE_CHECKING

from beets import config
from music_manager_runtime.logs import RedactingFilter
from pydantic import TypeAdapter

from beets_manager.adapter.beets.importer import IMPORT_OVERLAY
from beets_manager.adapter.beets.runtime import BeetsRuntime
from beets_manager.config.model import BeetsSettings
from tests.beets_env import BUNDLED_ONLY

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv


def test_the_musicbrainz_source_gives_each_release_its_genres(
    beets_env: BeetsEnv,
) -> None:
    del beets_env
    assert config["musicbrainz"]["genres"].get(bool) is True


def test_an_import_runs_no_lastgenre_stage_that_the_beets_config_enables(
    beets_env: BeetsEnv,
) -> None:
    beets_config = beets_env.root / "config.yaml"
    user = TypeAdapter(dict[str, object]).validate_json(beets_config.read_text())
    _ = beets_config.write_text(json.dumps({**user, "lastgenre": {"auto": True}}))
    settings = BeetsSettings(config_dir=beets_env.root, disabled_plugins=())
    _ = BeetsRuntime.start(settings, RedactingFilter(), BUNDLED_ONLY, IMPORT_OVERLAY)
    assert config["lastgenre"]["auto"].get(bool) is False
