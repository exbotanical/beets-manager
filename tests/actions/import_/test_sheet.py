import os
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from beets_manager.actions.import_.sheet import (
    EditedAlbum,
    SheetErrors,
    parse_sheet,
    render_sheet,
)
from beets_manager.core.albums.album import AlbumImport, Proposed
from beets_manager.core.library.backend import Candidate, PlannedFile, PlannedTags

FOLDER = Path("/downloads/one")
MATCH = Candidate(
    release_id="440955",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    source="Discogs",
    tracks=2,
    similarity=0.975,
)
# The raw string keeps the escapes that the TOML text contains.
EXPECTED = r"""
# Set the category and the genres of each album, save the file, then press Enter
# at the beets-manager prompt. An unchanged file accepts every proposal.
# genres = [] or genres = "-" sets no genres. A category or genre that no library
# album has is confirmed after Enter. Answering q at the prompt imports nothing.

# Categories in the library:
#   (none)
# Genres in the library:
#   "Classical", "Dark \"Ambient\"", "Drone", "Minimalism", "Noise", "Post-Minimalism",
#   "Steve Reich's Drone"

[[album]]
# match: 97.5%  Steve Reich - Drumming (1974), 2 tracks, Discogs 440955
folder = "/downloads/one"
category = "other" # from albums by Steve Reich
genres = [
    "Minimalism", # from Discogs release
    "Classical", # from albums by Steve Reich
]

[[album]]
# match: 97.5%  Steve\x01 Reich - Drumming (1974), 2 tracks, Discogs 440955
folder = "/downloads/two"
category = "" # no category from albums by Steve\x01 Reich
genres = []
""".removeprefix("\n")


def _album(
    folder: Path = FOLDER,
    category: Proposed | None = None,
    genres: tuple[Proposed, ...] = (),
    match: Candidate = MATCH,
) -> AlbumImport:
    return AlbumImport(
        import_id="p",
        folder=folder,
        release_id=match.release_id,
        match=match,
        manifest=(),
        files=(
            PlannedFile(
                source=folder / "01.flac",
                destination=Path("A/one/01.flac"),
                fields={},
                tags=PlannedTags(normalized=(), raw=(), genres=()),
            ),
        ),
        category=category or Proposed(value="other", source="albums by Steve Reich"),
        genres=genres,
        missing=0,
        missing_note="",
    )


def test_the_sheet_lists_each_album_with_its_proposals_and_their_sources() -> None:
    albums = [
        _album(
            genres=(
                Proposed(value="Minimalism", source="Discogs release"),
                Proposed(value="Classical", source="albums by Steve Reich"),
            )
        ),
        _album(
            Path("/downloads/two"),
            Proposed(value="", source="albums by Steve\x01 Reich"),
            match=replace(MATCH, artist="Steve\x01 Reich"),
        ),
    ]
    genres = {
        "Noise",
        "Drone",
        "Minimalism",
        "Classical",
        'Dark "Ambient"',
        "Post-Minimalism",
        "Steve Reich's Drone",
    }
    assert render_sheet(albums, set(), genres) == EXPECTED


@given(
    category=st.text(min_size=1),
    genres=st.lists(st.text(), max_size=3),
    source=st.text(),
)
def test_an_unchanged_sheet_reads_back_each_value_literally(
    category: str, genres: list[str], source: str
) -> None:
    album = _album(
        category=Proposed(value=category, source=source),
        genres=tuple(Proposed(value=genre, source=source) for genre in genres),
    )
    parsed = parse_sheet(render_sheet([album], {category}, set(genres)), [album])
    trimmed = (genre.strip() for genre in genres)
    assert parsed == {
        FOLDER: EditedAlbum(
            folder=FOLDER,
            category=category,
            genres=tuple(dict.fromkeys(genre for genre in trimmed if genre)),
        )
    }


@pytest.mark.parametrize(
    "text",
    [
        "album = [",
        "album = 1",
        '[[album]]\nfolder = "/downloads/one"\ncategory = "x"\ngenres = "Drone"',
        '[[album]]\nfolder = "/downloads/one"\ncategory = 1\ngenres = []',
        '[[album]]\nfolder = "/downloads/one"\ngenres = []',
        '[[album]]\nfolder = "/downloads/one"\ncategory = "x"\ngenres = []\nyear = 1',
        '[[album]]\nfolder = "/downloads/one"\ncategory = "x"\ngenres = [1]',
        (
            'colour = "red"\n'
            '[[album]]\nfolder = "/downloads/one"\ncategory = "x"\ngenres = []'
        ),
    ],
    ids=[
        "not-toml",
        "not-tables",
        "genres-text",
        "category-number",
        "no-category",
        "unknown-key",
        "genre-number",
        "unknown-top-key",
    ],
)
def test_a_sheet_of_the_wrong_shape_is_reported(text: str) -> None:
    assert isinstance(parse_sheet(text, [_album()]), SheetErrors)


ONE_VALID = '[[album]]\nfolder = "/downloads/one"\ncategory = "x"\ngenres = []\n'
EMPTY_CATEGORY = '[[album]]\nfolder = "/downloads/one"\ncategory = ""\ngenres = []'
TWO_NUMBERS = '[[album]]\nfolder = "/downloads/two"\ncategory = 1\ngenres = [1]'
NO_FOLDER = '[[album]]\ncategory = "x"\ngenres = []'
TOO_SHORT = "string should have at least 1 character"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            EMPTY_CATEGORY,
            (f"import.toml: /downloads/one: category: {TOO_SHORT}",),
        ),
        (
            ONE_VALID + TWO_NUMBERS,
            (
                "import.toml: /downloads/two: category: input should be a valid string",
                "import.toml: /downloads/two: genres.0: input should be a valid string",
            ),
        ),
        (
            ONE_VALID + NO_FOLDER,
            ("import.toml: [[album]] table 2: folder: field required",),
        ),
    ],
    ids=["empty-category", "second-album", "no-folder"],
)
def test_an_invalid_album_is_named_by_its_folder(
    text: str, expected: tuple[str, ...]
) -> None:
    albums = [_album(), _album(Path("/downloads/two"))]
    assert parse_sheet(text, albums) == SheetErrors(expected)


NOT_UTF_8 = Path(os.fsdecode(b"/downloads/caf\xe9"))


def test_a_folder_that_is_not_utf_8_is_named_and_read_back_by_its_label() -> None:
    album = _album(NOT_UTF_8)
    text = render_sheet([album], (), ())
    edited = parse_sheet(text, [album])
    assert ('folder = "/downloads/café"' in text, edited) == (
        True,
        {
            NOT_UTF_8: EditedAlbum(
                folder=Path("/downloads/café"), category="other", genres=()
            )
        },
    )


def test_two_folders_of_one_label_reject_the_sheet() -> None:
    albums = [_album(NOT_UTF_8), _album(Path("/downloads/café"))]
    text = render_sheet(albums, (), ())
    folders = r"/downloads/caf\xe9 and /downloads/caf\xc3\xa9"
    error = f"import.toml: {folders}: read as one name, /downloads/café"
    assert parse_sheet(text, albums) == SheetErrors(
        (f"{error}; import them in separate runs",)
    )
