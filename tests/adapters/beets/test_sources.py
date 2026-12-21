import pytest

from beets_manager.adapters.beets.sources import parse_release_id
from beets_manager.core.lookup.sources import Discogs, MusicBrainz
from tests.sources import FakeSource

MBID = "1a2b3c4d-1111-2222-3333-444455556666"


@pytest.mark.parametrize(
    ("source", "text", "expected"),
    [
        (MusicBrainz(), f"https://musicbrainz.org/release/{MBID}", MBID),
        (MusicBrainz(), "123", None),
        (Discogs(), "r123", "123"),
        (Discogs(), "[r123]", "123"),
        (Discogs(), "https://www.discogs.com/release/123-Some-Album", "123"),
        (Discogs(), MBID, None),
        (FakeSource(), "anything", "anything"),
    ],
)
def test_each_source_reads_its_release_ids_as_beets_does(
    source: MusicBrainz | Discogs | FakeSource, text: str, expected: str | None
) -> None:
    assert parse_release_id(source, text) == expected
