import tomllib
from typing import TYPE_CHECKING

import pytest
import tomlkit

from beets_manager.adapters.beets.manual import BeetsManualSheets
from tests.audio import write_flac

if TYPE_CHECKING:
    from pathlib import Path

VALID = {
    "albumartist": "Steve Reich",
    "album": "Drumming",
    "year": 1987,
    "label": "Nonesuch",
    "catalognum": "79170-2",
    "albumtype": "album",
    "media": "CD",
    "source": "a note",
    "tracks": [
        {"disc": 1, "number": 1, "title": "Part I"},
        {"disc": 1, "number": 2, "title": "Part II"},
    ],
}


def _files(folder: Path) -> list[Path]:
    write_flac(
        folder / "b.flac",
        {
            "TITLE": "Part II",
            "TRACKNUMBER": "2",
            "ARTIST": "Musicians",
            "ALBUMARTIST": "Steve Reich",
            "ALBUM": "Drumming",
            "DATE": "1987",
            "ORIGINALDATE": "1971",
            "LABEL": "Nonesuch",
        },
    )
    write_flac(folder / "a.flac", {"TRACKNUMBER": "1", "ALBUMARTIST": "Steve Reich"})
    _ = (folder / "c.flac").write_bytes(b"no FLAC stream")
    return [folder / "b.flac", folder / "a.flac", folder / "c.flac"]


@pytest.mark.usefixtures("beets_env")
def test_a_draft_is_filled_in_from_the_tags_and_names_of_the_files(
    tmp_path: Path,
) -> None:
    sheets = BeetsManualSheets(tmp_path / "manual")
    files = _files(tmp_path / "release")
    draft = tomllib.loads(sheets.draft(sheets.release_id(files), files))
    keys = ("albumartist", "year", "original_year", "label", "media", "tracks")
    assert {key: draft.get(key) for key in keys} == {
        "albumartist": "Steve Reich",
        "year": 1987,
        "original_year": 1971,
        "label": "Nonesuch",
        "media": "",
        "tracks": [
            {"disc": 1, "number": 1, "title": "c"},
            {"disc": 1, "number": 1, "title": "a"},
            {"disc": 1, "number": 2, "title": "Part II", "artist": "Musicians"},
        ],
    }


@pytest.mark.usefixtures("beets_env")
def test_a_draft_leaves_each_key_without_a_tag_empty(tmp_path: Path) -> None:
    sheets = BeetsManualSheets(tmp_path / "manual")
    files = _files(tmp_path / "release")[2:]
    draft = tomllib.loads(sheets.draft(sheets.release_id(files), files))
    assert draft == {
        "albumartist": "",
        "album": "",
        "year": 0,
        "original_year": "",
        "label": "",
        "catalognum": "",
        "albumtype": "",
        "media": "",
        "source": "",
        "tracks": [{"disc": 1, "number": 1, "title": "c"}],
    }


@pytest.mark.usefixtures("beets_env")
def test_a_stored_sheet_is_the_draft_and_keeps_the_release_id(tmp_path: Path) -> None:
    sheets = BeetsManualSheets(tmp_path / "manual")
    files = _files(tmp_path / "release")
    release_id = sheets.release_id(files)
    text = tomlkit.dumps(VALID)
    sheets.store(release_id, text)
    assert (
        sheets.release_id(list(reversed(files))) == release_id,
        sheets.draft(release_id, files),
        (tmp_path / "manual" / f"{release_id}.toml").read_text(),
    ) == (True, text, text)


@pytest.mark.parametrize(
    ("text", "tracks", "valid"),
    [
        (tomlkit.dumps(VALID), 2, True),
        (tomlkit.dumps(VALID), 3, False),
        (tomlkit.dumps({**VALID, "year": "late"}), 2, False),
        ("album = ", 2, False),
    ],
    ids=["valid", "track-count", "invalid-field", "no-toml"],
)
@pytest.mark.usefixtures("beets_env")
def test_a_sheet_has_problems_unless_it_describes_every_audio_file(
    tmp_path: Path, text: str, tracks: int, *, valid: bool
) -> None:
    sheets = BeetsManualSheets(tmp_path / "manual")
    assert (not sheets.problems(text, tracks)) is valid
