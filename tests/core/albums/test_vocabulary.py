from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.albums.vocabulary import (
    CategorizedAlbum,
    Vocabulary,
    fold_genre,
    genre_key,
    name_key,
    title_case,
)
from beets_manager.core.config.loader import load_settings
from tests.fakes import album_record

if TYPE_CHECKING:
    from beets_manager.core.library.records import AlbumRecord

CATEGORY_NAMES = load_settings(None).vocabulary.category_names


def _album(album_id: int, category: str, *genres: str) -> AlbumRecord:
    album = album_record(album_id, "X", f"Y{album_id}", Path(f"/lib/X/{album_id}"))
    return album.model_copy(update={"category": category, "genres": genres})


# "Post-Punk" is on two albums and "Post-punk" on one.
LIBRARY = Vocabulary.of(
    [
        _album(1, "Rock", "Post-Punk", "Synth Pop"),
        _album(2, "Rock", "Post-Punk", "Musique Concrète"),
        _album(3, "", "Post-punk", "Drum and Bass"),
        _album(4, "Western Art Music"),
    ],
    CATEGORY_NAMES,
    (),
)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Synth-pop", "Synth Pop"),
        ("post punk", "Post-Punk"),
        ("musique concrète", "Musique Concrète"),
        ("Drum & Bass", "drum and bass"),
        ("D.I.Y.", "DIY"),
        ("Hip-Hop", "hip hop"),
    ],
)
def test_genre_keys_ignore_case_spaces_hyphens_and_punctuation(
    first: str, second: str
) -> None:
    assert genre_key(first) == genre_key(second)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Secular Works, Vol. 2", "secularworksvol2"),
        ("\N{FULLWIDTH LATIN CAPITAL LETTER E}xtra Life", "extralife"),
        ("Cafe\N{COMBINING ACUTE ACCENT}", "caf\N{LATIN SMALL LETTER E WITH ACUTE}"),
        ("Simon & Garfunkel", "simongarfunkel"),
        ("!!!", "!!!"),
        ("", ""),
    ],
)
def test_name_keys_compare_artists_and_albums_as_genres_after_nfkc(
    name: str, expected: str
) -> None:
    assert name_key(name) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Alternative/Indie Rock", "alternative/indierock"),
        ("Musique Concrete", "musiqueconcrete"),
        ("Andean Folk", "andeanfolk"),
        ("  ", ""),
    ],
)
def test_genre_keys_keep_slashes_accents_and_words_that_contain_and(
    name: str, expected: str
) -> None:
    assert genre_key(name) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("footwork jungle", "Footwork Jungle"),
        ("dance-punk", "Dance-Punk"),
        ("pop rock", "Pop Rock"),
        ("rock in opposition", "Rock in Opposition"),
        ("the  sound of the city", "The Sound of the City"),
        ("a cappella", "A Cappella"),
        ("Rock And Roll", "Rock and Roll"),
        ("IDM", "IDM"),
        ("", ""),
    ],
)
def test_title_case(name: str, expected: str) -> None:
    assert title_case(name) == expected


@pytest.mark.parametrize(
    ("genre", "expected"),
    [
        ("post punk", "Post-Punk"),
        ("Synth-pop", "Synth Pop"),
        ("musique concrète", "Musique Concrète"),
        ("drum & bass", "Drum and Bass"),
        ("footwork jungle", "Footwork Jungle"),
    ],
)
def test_a_genre_takes_the_library_spelling_or_title_case(
    genre: str, expected: str
) -> None:
    assert LIBRARY.spelling(genre) == expected


# The library's categories are Rock and Western Art Music only.
@pytest.mark.parametrize(
    ("genre", "expected"),
    [
        ("rock", (True, "Rock")),
        ("Electronic Music", (True, "")),
        ("hip-hop", (True, "")),
        ("classical", (True, "Western Art Music")),
        ("western art music", (True, "Western Art Music")),
        ("Post-Punk", (False, "")),
        ("Pop Rock", (False, "")),
    ],
)
def test_genres_that_name_a_category(genre: str, expected: tuple[bool, str]) -> None:
    assert (LIBRARY.names_category(genre), LIBRARY.named_category(genre)) == expected


def test_the_vocabulary_keeps_categorized_albums_only() -> None:
    assert LIBRARY.albums == (
        CategorizedAlbum("Rock", frozenset({"postpunk", "synthpop"})),
        CategorizedAlbum("Rock", frozenset({"postpunk", "musiqueconcrète"})),
        CategorizedAlbum("Western Art Music", frozenset()),
    )


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Electronica", "electronica"),
        ("électronica", "electronica"),
        (" ELECTRÓNICA ", "electronica"),
        ("Musique\tConcrète", "musique concrete"),
        ("Drum  &   Bass", "drum & bass"),
        ("Straße", "strasse"),
        ("\N{FULLWIDTH LATIN SMALL LETTER M}etal", "metal"),
        ("", ""),
    ],
)
def test_fold_genre_drops_case_accents_and_repeated_whitespace(
    name: str, expected: str
) -> None:
    assert fold_genre(name) == expected


DENYING = Vocabulary.of(
    [
        _album(1, "Rock", "Electronica", "Post-Punk"),
        _album(2, "Rock", "Electronica"),
        _album(3, "Rock", "electronica."),
    ],
    CATEGORY_NAMES,
    ("Electronica",),
)


@pytest.mark.parametrize(
    ("genre", "expected"),
    [
        ("Electronica", True),
        ("electronica", True),
        ("Électronica", True),
        (" ELECTRÓNICA ", True),
        ("Electro-nica", True),
        ("electronica.", True),
        ("Electronic", False),
        ("Electronica Jazz", False),
        ("Post-Punk", False),
    ],
)
def test_a_denied_genre_matches_its_whole_name(genre: str, *, expected: bool) -> None:
    assert DENYING.denies(genre) is expected


def test_a_denied_genre_keeps_no_library_spelling() -> None:
    # "Electronica" is on two albums and "electronica." on one; both are denied.
    assert DENYING.spelling("ELECTRONICA!") == "ELECTRONICA!"
