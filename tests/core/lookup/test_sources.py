import pytest

from beets_manager.core.lookup.sources import (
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
    ("source", "emptied"),
    [(MusicBrainz(), False), (Discogs(), True), (MANUAL, True)],
    ids=["musicbrainz", "discogs", "manual"],
)
def test_only_a_source_other_than_musicbrainz_empties_the_musicbrainz_ids(
    source: MetadataSource, *, emptied: bool
) -> None:
    empty = {
        **dict.fromkeys(MUSICBRAINZ_ID_FIELDS, ""),
        **dict.fromkeys(MUSICBRAINZ_ID_LISTS, ()),
    }
    assert source.import_fields() == (empty if emptied else {})


def test_the_registry_holds_musicbrainz_discogs_and_the_manual_source() -> None:
    assert [type(source) for source in SOURCES] == [MusicBrainz, Discogs, Manual]


GROUP_MBID = "5c1a2b3d-1111-2222-3333-444455556666"


@pytest.mark.parametrize(
    ("source", "text", "expected"),
    [
        (
            MusicBrainz(),
            f"https://musicbrainz.org/release-group/{GROUP_MBID}",
            GROUP_MBID,
        ),
        (MusicBrainz(), f"https://musicbrainz.org/release/{GROUP_MBID}", None),
        (MusicBrainz(), GROUP_MBID, None),
        (Discogs(), "m123", "123"),
        (Discogs(), "[m123]", "123"),
        (Discogs(), "https://www.discogs.com/master/123-Ladytron-Witching-Hour", "123"),
        (Discogs(), "https://www.discogs.com/Ladytron-Witching-Hour/master/123", "123"),
        (Discogs(), "123", None),
        (Discogs(), "r123", None),
        (Discogs(), "https://www.discogs.com/release/123-Ladytron", None),
        (MANUAL, "m123", None),
    ],
)
def test_each_source_reads_the_ids_of_its_release_groups(
    source: MetadataSource, text: str, expected: str | None
) -> None:
    assert source.group_id(text) == expected
