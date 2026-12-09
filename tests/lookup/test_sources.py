import pytest

from beets_manager.lookup.sources import (
    MANUAL,
    MUSICBRAINZ_ID_FIELDS,
    MUSICBRAINZ_ID_LISTS,
    SOURCES,
    Discogs,
    Manual,
    MetadataSource,
    MusicBrainz,
    Sources,
)
from tests.sources import TEST_SOURCES, FakeSource


@pytest.mark.parametrize(
    ("loaded", "expected"),
    [
        (
            ("musicbrainz", "discogs", "manualrelease", "fakesource"),
            "MusicBrainz, Discogs, or FakeSource",
        ),
        (("discogs", "manualrelease", "fakesource"), "Discogs or FakeSource"),
        (("fakesource", "fetchart"), "FakeSource"),
    ],
    ids=["all", "two", "one"],
)
def test_a_run_names_the_searched_sources_that_beets_loaded(
    loaded: tuple[str, ...], expected: str
) -> None:
    assert Sources.of(TEST_SOURCES).loaded(loaded).describe() == expected


def test_a_registered_source_is_found_by_the_name_of_its_candidates() -> None:
    sources = Sources.of(TEST_SOURCES)
    labels = ("fakesource", "Discogs", "manual")
    assert [type(sources.by_label(label)) for label in labels] == [
        FakeSource,
        Discogs,
        Manual,
    ]


def test_the_manual_source_is_not_searched() -> None:
    sources = Sources.of(SOURCES)
    assert [type(source) for source in sources.searched] == [MusicBrainz, Discogs]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (MusicBrainz(), {}),
        (Discogs(), {}),
        (
            MANUAL,
            {
                **dict.fromkeys(MUSICBRAINZ_ID_FIELDS, ""),
                **dict.fromkeys(MUSICBRAINZ_ID_LISTS, ()),
            },
        ),
    ],
    ids=["musicbrainz", "discogs", "manual"],
)
def test_only_a_source_without_musicbrainz_ids_empties_their_fields(
    source: MetadataSource, expected: dict[str, object]
) -> None:
    assert source.import_fields() == expected


def test_the_registry_holds_musicbrainz_discogs_and_the_manual_source() -> None:
    assert [type(source) for source in SOURCES] == [MusicBrainz, Discogs, Manual]
