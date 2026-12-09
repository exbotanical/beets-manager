import tomllib
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import tomlkit
from beets import metadata_plugins
from pydantic import ValidationError

from beetsplug.manualrelease import album_info, parse_release, release_id

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

NEXT_YEAR = datetime.now(UTC).year + 1
RELEASE = {
    "albumartist": "Steve Reich",
    "album": "Drumming",
    "year": 1987,
    "original_year": 1971,
    "label": "Nonesuch",
    "catalognum": "79170-2",
    "albumtype": "album",
    "media": "CD",
    "source": "https://example.org/drumming",
    "tracks": [
        {"disc": 2, "number": 1, "title": "Part III"},
        {"disc": 1, "number": 1, "title": "Part I"},
        {"disc": 1, "number": 2, "title": "Part II", "artist": "Musicians"},
    ],
}


def _sheet(**changes: object) -> str:
    release = {**RELEASE, **changes}
    return tomlkit.dumps({k: v for k, v in release.items() if v is not None})


def _tracks(*changes: dict[str, object]) -> list[dict[str, object]]:
    return [
        {"disc": 1, "number": 1, "title": "Part I", **changes[0]},
        *({"disc": 1, "number": 2, "title": "Part II", **c} for c in changes[1:]),
    ]


@pytest.mark.parametrize(
    "changes",
    [
        {"albumartist": ""},
        {"album": "  "},
        {"albumartist": None},
        {"year": 1859},
        {"year": NEXT_YEAR + 1},
        {"original_year": 1500},
        {"year": ""},
        {"tracks": []},
        {"tracks": _tracks({}, {"number": 1})},
        {"tracks": _tracks({"disc": 0})},
        {"tracks": _tracks({"number": 0})},
        {"tracks": _tracks({"title": " "})},
        {"tracks": _tracks({"artist": ""})},
        {"tracks": _tracks({"length": 180})},
        {"genre": "Minimalism"},
    ],
    ids=[
        "empty-albumartist",
        "blank-album",
        "no-albumartist",
        "year-too-early",
        "year-too-late",
        "original-year-too-early",
        "empty-year",
        "no-tracks",
        "repeated-position",
        "disc-zero",
        "number-zero",
        "blank-title",
        "empty-artist",
        "unknown-track-key",
        "unknown-key",
    ],
)
def test_an_invalid_sheet_is_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _ = parse_release(_sheet(**changes))


OPTIONAL = ("original_year", "label", "catalognum", "albumtype", "media", "source")


@pytest.mark.parametrize("value", [None, "", "  "], ids=["absent", "empty", "blank"])
def test_an_optional_key_without_a_value_leaves_its_field_unset(
    value: str | None,
) -> None:
    release = parse_release(_sheet(**dict.fromkeys(OPTIONAL, value)))
    info = album_info("manual-1", release)
    assert (
        [getattr(release, key) for key in OPTIONAL],
        (info.original_year, info.label, info.catalognum, info.albumtype),
        (info.albumtypes, info.media, info.year),
        {key: info.item_data[key] for key in ("label", "albumtypes", "source")},
    ) == (
        [None] * len(OPTIONAL),
        (None, None, None, None),
        (None, None, 1987),
        {"label": None, "albumtypes": None, "source": None},
    )


def test_a_sheet_that_is_no_toml_is_rejected() -> None:
    with pytest.raises(tomllib.TOMLDecodeError):
        _ = parse_release("album = ")


def test_a_release_becomes_a_candidate_whose_tracks_follow_disc_and_number() -> None:
    info = album_info("manual-1", parse_release(_sheet()))
    assert (
        (info.album_id, info.artist, info.album, info.year, info.original_year),
        (info.label, info.catalognum, info.albumtype, info.media, info.mediums),
        info.data_source,
        [
            (t.index, t.medium, t.medium_index, t.medium_total, t.title, t.artist)
            for t in info.tracks
        ],
    ) == (
        ("manual-1", "Steve Reich", "Drumming", 1987, 1971),
        ("Nonesuch", "79170-2", "album", "CD", 2),
        "Manual",
        [
            (1, 1, 1, 2, "Part I", "Steve Reich"),
            (2, 1, 2, 2, "Part II", "Musicians"),
            (3, 2, 1, 1, "Part III", "Steve Reich"),
        ],
    )


def test_the_release_id_depends_on_the_audio_alone(tmp_path: Path) -> None:
    for name, content in (("a", b"one"), ("b", b"two"), ("c", b"one"), ("d", b"two")):
        _ = (tmp_path / name).write_bytes(content)
    first = release_id([tmp_path / "a", tmp_path / "b"])
    assert (
        release_id([tmp_path / "d", tmp_path / "c"]) == first,
        release_id([tmp_path / "a", tmp_path / "a"]) == first,
        len(first.removeprefix("manual-")),
    ) == (True, False, 64)


@pytest.mark.parametrize(
    ("stored", "requested", "found"),
    [
        (True, "manual-" + "a" * 64, True),
        (False, "manual-" + "a" * 64, False),
        (True, "manual-" + "A" * 64, False),
        (True, "rel-drumming", False),
        (True, "manual-../" + "a" * 64, False),
    ],
    ids=["known", "unknown", "not-hex", "foreign", "path"],
)
def test_the_source_finds_only_a_stored_release_by_its_id(
    beets_env: BeetsEnv, requested: str, *, stored: bool, found: bool
) -> None:
    directory = beets_env.root / "manual"
    directory.mkdir()
    if stored:
        _ = (directory / f"manual-{'a' * 64}.toml").write_text(_sheet())
    info = metadata_plugins.album_for_id(requested, "Manual")
    assert (info is not None) is found
