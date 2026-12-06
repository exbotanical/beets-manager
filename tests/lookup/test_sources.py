import pytest
from music_manager_runtime.errors import UsageError

from beets_manager.lookup.sources import SOURCES, Discogs, MusicBrainz, Sources
from tests.sources import TEST_SOURCES, FakeSource


@pytest.mark.parametrize(
    ("disabled", "loaded", "expected"),
    [
        (
            (),
            ("musicbrainz", "discogs", "fakesource"),
            "MusicBrainz, Discogs, or FakeSource",
        ),
        (
            ("discogs",),
            ("musicbrainz", "discogs", "fakesource"),
            "MusicBrainz or FakeSource",
        ),
        ((), ("fakesource", "fetchart"), "FakeSource"),
    ],
    ids=["all", "disabled", "loaded"],
)
def test_a_run_matches_with_the_enabled_sources_that_beets_loaded(
    disabled: tuple[str, ...], loaded: tuple[str, ...], expected: str
) -> None:
    assert Sources.of(TEST_SOURCES, disabled).loaded(loaded).describe() == expected


def test_a_registered_source_is_found_by_the_name_of_its_candidates() -> None:
    sources = Sources.of(TEST_SOURCES, ())
    assert [type(sources.by_label(label)) for label in ("fakesource", "Discogs")] == [
        FakeSource,
        Discogs,
    ]


def test_an_unknown_source_is_a_usage_error() -> None:
    with pytest.raises(UsageError):
        _ = Sources.of(SOURCES, ("spotify",))


def test_a_disabled_source_sets_no_options_and_is_named_disabled() -> None:
    sources = Sources.of(SOURCES, ("musicbrainz",))
    assert (sources.disabled, [type(s) for s in sources.enabled]) == (
        ("musicbrainz",),
        [Discogs],
    )


def test_the_registry_holds_musicbrainz_and_discogs() -> None:
    assert [type(source) for source in SOURCES] == [MusicBrainz, Discogs]
