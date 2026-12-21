import pytest

from beets_manager.adapters.beets.records import release_id_text


@pytest.mark.parametrize(
    ("album_id", "expected"),
    [
        (440955, "440955"),
        (
            "4f2a8b3c-0d1e-4f5a-9b6c-7d8e9f0a1b2c",
            "4f2a8b3c-0d1e-4f5a-9b6c-7d8e9f0a1b2c",
        ),
        ("", ""),
        (None, ""),
    ],
    ids=["discogs-int", "musicbrainz-uuid", "empty", "unset"],
)
def test_release_id_text(album_id: object, expected: str) -> None:
    assert release_id_text(album_id) == expected
