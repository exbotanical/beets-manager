from pathlib import Path

from beets_manager.interfaces.web.models import GenreOption
from beets_manager.interfaces.web.queue.vocabulary import picker_options
from tests.fakes import FakeLibrary, album_record
from tests.settings import isolated_settings

ALBUM = album_record(1, "Steve Reich", "Drumming", Path("/music/Steve Reich/Drumming"))
LIBRARY = FakeLibrary.of(
    Path("/music"),
    [
        ALBUM.model_copy(
            update={
                "genres": ("Hip Hop", "Minimalism", "Electronica"),
                "category": "Western Art Music",
            }
        )
    ],
)


def test_the_pickers_offer_each_genre_once_without_the_denied_ones(
    tmp_path: Path,
) -> None:
    settings = isolated_settings(
        tmp_path,
        "[vocabulary]",
        'known_genres = ["Hip-Hop", "Classical", "Drone", "Nu Jazz"]',
        'known_categories = ["Drone", "western art music"]',
        'denied_genres = ["Nu Jazz", "Electronica"]',
    )
    assert picker_options(settings, LIBRARY, ["drone", "Kosmische"]) == (
        [
            GenreOption(name="Hip-Hop", category=None),
            GenreOption(name="Classical", category="Western Art Music"),
            GenreOption(name="Drone", category="Drone"),
            GenreOption(name="Minimalism", category=None),
            GenreOption(name="Kosmische", category=None),
        ],
        ["Drone", "western art music"],
    )
