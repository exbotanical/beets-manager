from typing import TYPE_CHECKING

import pytest
from beets.library import Library
from music_manager_runtime.errors import ConfigError
from music_manager_runtime.logs import RedactingFilter

from beets_manager.adapters.beets.runtime import BeetsRuntime
from beets_manager.common.errors import LibraryError
from beets_manager.core.config.model import BeetsSettings
from beets_manager.core.library.selectors import (
    AllOf,
    FieldEquals,
    ItemsUnder,
    QueryWords,
    Selector,
)
from beets_manager.core.lookup.sources import Sources
from tests.audio import write_flac
from tests.beets_env import BUNDLED_ONLY, AlbumSpec
from tests.sources import NO_GROUPS

NO_SOURCES = Sources((), ())

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv


def _seed(env: BeetsEnv) -> None:
    for spec in (
        AlbumSpec("Nurse With Wound", "Chance", env.music / "Nurse With Wound/Chance"),
        AlbumSpec("Nurse With Wound", "Live", env.music / "Nurse With Wound/Live"),
        AlbumSpec("The Godz", "Contact High", env.music / "The Godz/Contact High"),
    ):
        _ = env.add_album(spec)


@pytest.mark.parametrize(
    ("selector", "expected"),
    [
        (None, {"Chance", "Live", "Contact High"}),
        (FieldEquals("albumartist", "Nurse With Wound"), {"Chance", "Live"}),
        (FieldEquals("albumartist", "Nurse"), set[str]()),
        (
            AllOf(
                (
                    FieldEquals("albumartist", "Nurse With Wound"),
                    FieldEquals("album", "Live"),
                )
            ),
            {"Live"},
        ),
        (QueryWords(("album::(?i)live",)), {"Live"}),
        (
            QueryWords(("album:Chance", ",", "album:Contact")),
            {"Chance", "Contact High"},
        ),
    ],
)
def test_albums_by_selector(
    beets_env: BeetsEnv, selector: Selector | None, expected: set[str]
) -> None:
    _seed(beets_env)
    albums = beets_env.open().albums(selector)
    assert {album.album for album in albums} == expected


def test_items_under_selects_by_folder(beets_env: BeetsEnv) -> None:
    _seed(beets_env)
    library = beets_env.open()
    folder = beets_env.music / "Nurse With Wound"
    assert (
        sorted(album.album for album in library.albums(ItemsUnder(folder))),
        sorted(item.path.parent.name for item in library.items_under(folder)),
    ) == (["Chance", "Live"], ["Chance", "Live"])


def test_records_parse_flexible_text(beets_env: BeetsEnv) -> None:
    folder = beets_env.music / "Steve Reich/Drumming"
    album_id = beets_env.add_album(
        AlbumSpec(
            "Steve Reich",
            "Drumming",
            folder,
            titles=("Part I", "Part II"),
            mb_albumid="rel-1",
            year=1974,
            genres=("Minimalism", "Classical"),
            flexible={
                "missing": "2",
                "category": "50% off",
                "check_overrides": "first line\nsecond line",
                "manual_id": "manual-1",
            },
        )
    )
    library = beets_env.open()
    album = library.album(album_id)
    assert album is not None
    assert (
        album.model_dump(exclude={"id"}),
        [
            (item.track, item.title, item.path, item.format)
            for item in library.album_items(album_id)
        ],
    ) == (
        {
            "albumartist": "Steve Reich",
            "album": "Drumming",
            "year": 1974,
            "mb_albumid": "rel-1",
            "manual_id": "manual-1",
            "discogs_albumid": 0,
            "path": folder,
            "artpath": None,
            "genres": ("Minimalism", "Classical"),
            "category": "50% off",
            "missing": 2,
            "missing_note": "",
            "check_overrides": "first line\nsecond line",
        },
        [
            (1, "Part I", folder / "01 Part I.flac", "FLAC"),
            (2, "Part II", folder / "02 Part II.flac", "FLAC"),
        ],
    )


def test_set_fields_stores_text_and_lists(beets_env: BeetsEnv) -> None:
    album_id = beets_env.add_album(AlbumSpec("A", "B", beets_env.music / "A/B"))
    library = beets_env.open()
    library.set_fields(
        album_id,
        {"category": "noise", "missing": 1, "genres": ("Drone", "Noise")},
    )
    album = library.album(album_id)
    assert album is not None
    assert (album.category, album.missing, album.genres) == (
        "noise",
        1,
        ("Drone", "Noise"),
    )


def test_remove_album_keeps_its_files(beets_env: BeetsEnv) -> None:
    folder = beets_env.music / "A/B"
    write_flac(folder / "01 One.flac", {"TITLE": "One"})
    album_id = beets_env.add_album(AlbumSpec("A", "B", folder))
    library = beets_env.open()
    library.remove_album(album_id)
    library.remove_album(album_id)
    assert (
        library.album(album_id),
        library.items_under(folder),
        (folder / "01 One.flac").is_file(),
    ) == (None, [], True)


def test_move_album_moves_files_to_their_destination(beets_env: BeetsEnv) -> None:
    downloads = beets_env.root.parent / "downloads/x"
    write_flac(downloads / "01 One.flac", {"TITLE": "One"})
    album_id = beets_env.add_album(AlbumSpec("A", "B", downloads))
    moved = beets_env.open().move_album(album_id)
    assert (moved.path, (beets_env.music / "A/B/01 One.flac").is_file()) == (
        beets_env.music / "A/B",
        True,
    )


@pytest.mark.parametrize("operation", ["album_items", "move_album", "set_fields"])
def test_operations_on_an_absent_album_raise(
    beets_env: BeetsEnv, operation: str
) -> None:
    library = beets_env.open()
    calls = {
        "album_items": lambda: library.album_items(9),
        "move_album": lambda: library.move_album(9),
        "set_fields": lambda: library.set_fields(9, {"category": "x"}),
    }
    with pytest.raises(LibraryError):
        _ = calls[operation]()


def test_scratch_copy_leaves_the_live_library_unchanged(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    album_id = beets_env.add_album(AlbumSpec("A", "B", beets_env.music / "A/B"))
    scratch_dir = tmp_path / "scratch"
    scratch_dir.mkdir()
    scratch, _ = beets_env.runtime.open_scratch(scratch_dir, NO_SOURCES, NO_GROUPS)
    scratch.remove_album(album_id)
    assert (scratch.album(album_id), beets_env.open().album(album_id) is not None) == (
        None,
        True,
    )


def test_missing_library_is_a_config_error(beets_env: BeetsEnv, tmp_path: Path) -> None:
    beets_env.library_path.unlink()
    with pytest.raises(ConfigError):
        _ = beets_env.open()
    with pytest.raises(ConfigError):
        _ = beets_env.runtime.open_scratch(tmp_path, NO_SOURCES, NO_GROUPS)


def test_an_album_without_items_has_no_path(beets_env: BeetsEnv) -> None:
    album_id = beets_env.add_album(AlbumSpec("A", "B", beets_env.music / "A/B"))
    library = Library(beets_env.library_path, str(beets_env.music))
    for item in library.items():
        item.remove(with_album=False)
    album = beets_env.open().album(album_id)
    assert album is not None
    assert album.path is None


def test_query_words_select_only_on_their_own(beets_env: BeetsEnv) -> None:
    selector = AllOf((FieldEquals("album", "B"), QueryWords(("album:B",))))
    with pytest.raises(LibraryError):
        _ = beets_env.open().albums(selector)


def test_an_overlay_value_replaces_the_config_value(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    settings = BeetsSettings(config_dir=beets_env.root, disabled_plugins=())
    runtime = BeetsRuntime.start(
        settings,
        RedactingFilter(),
        BUNDLED_ONLY,
        {"directory": str(tmp_path / "other")},
    )
    assert runtime.directory == tmp_path / "other"
