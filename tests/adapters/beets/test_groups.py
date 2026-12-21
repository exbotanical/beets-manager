from typing import TYPE_CHECKING

from beets_manager.adapters.beets.groups import BeetsReleaseGroups
from beets_manager.core.library.backend import SourceFailure
from tests.sources import FakeSource

if TYPE_CHECKING:
    from tests.beets_env import BeetsEnv


def test_a_source_of_neither_discogs_nor_musicbrainz_lists_no_groups(
    beets_env: BeetsEnv,
) -> None:
    del beets_env
    assert isinstance(BeetsReleaseGroups().versions(FakeSource(), "g1"), SourceFailure)
