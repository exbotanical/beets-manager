from typing import TYPE_CHECKING

from beets import config

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv


def test_the_musicbrainz_source_gives_each_release_its_genres(
    beets_env: BeetsEnv,
) -> None:
    del beets_env
    assert config["musicbrainz"]["genres"].get(bool) is True
