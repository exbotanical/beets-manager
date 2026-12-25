from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from beets import config

from beets_manager.adapters.beets.tags import source_tags
from beets_manager.common.errors import LibraryError
from beets_manager.core.library.backend import (
    AssignedFile,
    Candidate,
    MatchReport,
    NoCandidates,
    NoMatch,
    PathSegment,
    PlannedFile,
    SourceFailed,
    SourceFailure,
    Track,
    UnreadableFiles,
)
from beets_manager.core.library.retag import TagChange
from beets_manager.core.lookup.groups import GroupLookup, Version
from beets_manager.core.lookup.sources import SOURCES, Sources
from tests.audio import write_flac
from tests.beets_env import AlbumSpec
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack
from tests.sources import (
    DISCOGS_SOURCES,
    NO_GROUPS,
    TEST_SOURCES,
    FakeGroups,
    source_error,
)

if TYPE_CHECKING:
    from beets_manager.adapters.beets.matcher import BeetsMatcher
    from beets_manager.core.library.backend import ChosenFile, LibraryBackend
    from beets_manager.core.lookup.sources import MetadataSource
    from tests.beets_env import BeetsEnv

DRUMMING = FakeRelease(
    album_id="rel-drumming",
    artist="Steve Reich",
    album="Drumming",
    year=1974,
    genres=["Minimal", "Contemporary"],
    tracks=[
        FakeTrack(title="Part I", medium_index=1),
        FakeTrack(title="Part II", medium_index=2),
        FakeTrack(title="Part III", medium_index=3),
    ],
)
OTHER = FakeRelease(
    album_id="rel-other",
    artist="Someone Else",
    album="Elsewhere",
    year=1990,
    tracks=[FakeTrack(title="Nothing", medium_index=1)],
)
DESTINATION = Path("Steve Reich/Drumming")


def _folder(
    env: BeetsEnv, genres: str = "Minimalism", album: str = "Drumming"
) -> list[Path]:
    folder = env.root.parent / "downloads/drumming"
    files = [folder / "01.flac", folder / "02.flac"]
    for number, (path, title) in enumerate(
        zip(files, ("Part I", "Part II"), strict=True)
    ):
        write_flac(
            path,
            {
                "TITLE": title,
                "TRACKNUMBER": str(number + 1),
                "ARTIST": "Steve Reich",
                "ALBUM": album,
                "GENRE": genres,
            },
        )
    return files


def _scratch(
    env: BeetsEnv,
    tmp_path: Path,
    sources: Sources | None = None,
    groups: GroupLookup = NO_GROUPS,
) -> tuple[LibraryBackend, BeetsMatcher]:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    library, matcher = env.runtime.open_scratch(
        scratch, sources or Sources.of(TEST_SOURCES), groups
    )
    env.owns(library)
    return library, matcher


def test_match_by_id_reports_the_release_and_previews_paths(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING, OTHER]))
    files = _folder(beets_env)
    _, matcher = _scratch(beets_env, tmp_path)
    report = matcher.match(files, "rel-drumming")
    assert isinstance(report, MatchReport)
    assert (
        report.candidates,
        report.assigned,
        report.unassigned,
        report.tag_genres,
        report.release_genres,
        report.existing,
        report.duplicates,
        report.duplicate_key,
        [
            (f.source, f.destination)
            for f in matcher.destinations(matcher.preview(), None)
        ],
    ) == (
        (
            Candidate(
                release_id="rel-drumming",
                artist="Steve Reich",
                album="Drumming",
                year=1974,
                source="FakeSource",
                tracks=3,
                similarity=report.best.similarity,
            ),
        ),
        (
            AssignedFile(path=files[0], track=Track(disc=1, number=1, title="Part I")),
            AssignedFile(path=files[1], track=Track(disc=1, number=2, title="Part II")),
        ),
        (),
        ("Minimalism",),
        ("Minimal", "Contemporary"),
        (),
        (),
        ("Steve Reich", "Drumming"),
        [
            (files[0], DESTINATION / "01 Part I.flac"),
            (files[1], DESTINATION / "02 Part II.flac"),
        ],
    )


def _previewed(
    env: BeetsEnv, tmp_path: Path, sources: Sources | None = None
) -> tuple[LibraryBackend, BeetsMatcher, tuple[PlannedFile, ...]]:
    library, matcher = _scratch(env, tmp_path, sources)
    _ = matcher.match(_folder(env, album="drumming"), "rel-drumming")
    return library, matcher, matcher.destinations(matcher.preview(), None)


def test_the_preview_lists_each_file_s_tag_changes_in_both_views_apart_from_its_genres(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    tags = _previewed(beets_env, tmp_path)[2][0].tags
    assert (
        TagChange("album", ("drumming",), ("Drumming",)) in tags.normalized,
        TagChange("ALBUM", ("drumming",), ("Drumming",)) in tags.raw,
        [
            row.tag
            for row in (*tags.normalized, *tags.raw)
            if "GENRE" in row.tag.upper()
        ],
        tags.genres,
    ) == (True, True, [], ("Minimalism",))


def test_a_discogs_preview_writes_the_release_id_tag(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    release = DRUMMING.model_copy(
        update={"album_id": "123", "extra": {"discogs_albumid": 123}}
    )
    beets_env.write_releases(FakeCatalog(releases=[release], integer_ids=True))
    source_tags().use(DISCOGS_SOURCES)
    _, matcher = _scratch(beets_env, tmp_path, Sources.of(DISCOGS_SOURCES))
    _ = matcher.match(_folder(beets_env), "123")
    raw = matcher.preview()[0].tags.raw
    assert [row.after for row in raw if row.tag == "DISCOGS_RELEASE_ID"] == [("123",)]


def test_the_preview_keeps_the_file_s_beets_fields(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    fields = _previewed(beets_env, tmp_path)[2][0].fields
    assert (fields["title"], fields["albumartist"], "path" in fields) == (
        "Part I",
        "Steve Reich",
        False,
    )


def _segments(chosen: tuple[ChosenFile, ...]) -> tuple[str, ...]:
    return tuple(segment.text for segment in chosen[0].segments)


def test_a_path_format_of_category_and_genres_follows_the_choice(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    config["paths"]["default"].set(
        "$category/$genres/$albumartist/$album%aunique{}/$track $title"
    )
    _, matcher, files = _previewed(beets_env, tmp_path)
    jazz = matcher.chosen(files, {"category": "Jazz", "genres": ("Zeuhl",)}, None)
    electronic = matcher.chosen(
        files, {"category": "Electronic", "genres": ("Krautrock",)}, None
    )
    assert (_segments(jazz)[:2], _segments(electronic)[:2]) == (
        ("Jazz", "Zeuhl"),
        ("Electronic", "Krautrock"),
    )


def test_a_taken_path_gets_the_name_that_beets_picks(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    taken = beets_env.music / DESTINATION / "01 Part I.flac"
    taken.parent.mkdir(parents=True)
    _ = taken.write_bytes(b"16-bit")
    _, matcher, files = _previewed(beets_env, tmp_path)
    chosen = matcher.chosen(files, {"genres": ("Minimalism",)}, None)
    assert (_segments(chosen)[-1], chosen[0].destination) == (
        "01 Part I.1.flac",
        DESTINATION / "01 Part I.1.flac",
    )


def test_the_chosen_genres_set_the_raw_genre_key(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    _, matcher, files = _previewed(beets_env, tmp_path)
    chosen = matcher.chosen(files, {"genres": ("Zeuhl",)}, None)
    assert chosen[0].genre_tags == (TagChange("GENRE", ("Minimalism",), ("Zeuhl",)),)


def test_choosing_leaves_the_scratch_library_as_it_was(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    library, matcher, files = _previewed(beets_env, tmp_path)
    before = library.albums()
    kept = matcher.chosen(files, {"genres": ("Zeuhl",)}, None)
    replaced = matcher.chosen(files, {"genres": ("Zeuhl",)}, old)
    assert (
        library.albums(),
        kept[0].destination.parent != DESTINATION,
        replaced[0].destination.parent,
        replaced[0].segments[0],
    ) == (
        before,
        True,
        DESTINATION,
        PathSegment("Steve Reich", pending=False, waiting_on=()),
    )


def test_search_ranks_candidates(beets_env: BeetsEnv, tmp_path: Path) -> None:
    beets_env.write_releases(FakeCatalog(releases=[OTHER, DRUMMING]))
    _, matcher = _scratch(beets_env, tmp_path)
    report = matcher.match(_folder(beets_env), None)
    assert isinstance(report, MatchReport)
    assert ([c.release_id for c in report.candidates], report.failed_sources) == (
        ["rel-drumming", "rel-other"],
        (),
    )


UNREACHABLE = FakeCatalog(releases=[DRUMMING], unreachable=True)
FAILED = ("FakeSource",)
REFUSED = "connection refused"
NO_CANDIDATES = NoMatch(NoCandidates())


@pytest.mark.parametrize(
    ("catalog", "release_id", "expected"),
    [
        (FakeCatalog(), "rel-drumming", NO_CANDIDATES),
        (FakeCatalog(), None, NO_CANDIDATES),
        (
            UNREACHABLE,
            "rel-drumming",
            NoMatch(
                SourceFailed(
                    failure=source_error(
                        f"Error in 'FakeSource.albums_for_ids': {REFUSED}"
                    )
                ),
                FAILED,
            ),
        ),
        (
            UNREACHABLE,
            None,
            NoMatch(
                SourceFailed(
                    failure=source_error(f"Error searching FakeSource: {REFUSED}")
                ),
                FAILED,
            ),
        ),
    ],
    ids=["no-release", "search-finds-none", "lookup-error", "search-error"],
)
def test_no_match(
    beets_env: BeetsEnv,
    tmp_path: Path,
    catalog: FakeCatalog,
    release_id: str | None,
    expected: NoMatch,
) -> None:
    beets_env.write_releases(catalog)
    _, matcher = _scratch(beets_env, tmp_path)
    assert matcher.match(_folder(beets_env), release_id) == expected


def test_candidates_of_a_source_that_is_not_registered_do_not_count(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    _, matcher = _scratch(beets_env, tmp_path, Sources.of(SOURCES))
    assert matcher.match(_folder(beets_env), "rel-drumming") == NO_CANDIDATES


def test_unreadable_file_is_an_error(beets_env: BeetsEnv, tmp_path: Path) -> None:
    folder = tmp_path / "broken"
    folder.mkdir()
    _ = (folder / "01.flac").write_text("not audio")
    _, matcher = _scratch(beets_env, tmp_path)
    outcome = matcher.match([folder / "01.flac"], None)
    assert isinstance(outcome, NoMatch)
    assert isinstance(outcome.reason, UnreadableFiles)


def test_library_albums_of_the_release_and_duplicates(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    same = beets_env.add_album(
        AlbumSpec("Steve Reich", "Live", tmp_path / "a", mb_albumid="rel-drumming")
    )
    duplicate = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", tmp_path / "b")
    )
    _, matcher = _scratch(beets_env, tmp_path)
    report = matcher.match(_folder(beets_env), "rel-drumming")
    assert isinstance(report, MatchReport)
    assert (
        [album.id for album in report.existing],
        [album.id for album in report.duplicates],
    ) == ([same], [duplicate])


@pytest.mark.parametrize(
    ("sources", "fields", "found"),
    [
        (DISCOGS_SOURCES, {"discogs_albumid": "123"}, True),
        (DISCOGS_SOURCES, {"mb_albumid": "123"}, False),
        (TEST_SOURCES, {"manual_id": "manual-123"}, False),
    ],
    ids=["discogs-id", "musicbrainz-field", "manual-id"],
)
def test_a_release_is_in_the_library_by_the_id_field_of_its_source(
    beets_env: BeetsEnv,
    tmp_path: Path,
    sources: tuple[MetadataSource, ...],
    fields: dict[str, str],
    *,
    found: bool,
) -> None:
    release = DRUMMING.model_copy(update={"album_id": "123"})
    beets_env.write_releases(FakeCatalog(releases=[release], integer_ids=True))
    spec = AlbumSpec("Steve Reich", "Live", tmp_path / "a", flexible=fields)
    album_id = beets_env.add_album(spec)
    _, matcher = _scratch(beets_env, tmp_path, Sources.of(sources))
    report = matcher.match(_folder(beets_env), "123")
    assert isinstance(report, MatchReport)
    assert ([album.id for album in report.existing] == [album_id]) is found


def test_destinations_of_a_replacement_drop_the_disambiguation(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    library, matcher = _scratch(beets_env, tmp_path)
    _ = matcher.match(_folder(beets_env), "rel-drumming")
    files = matcher.preview()
    kept = matcher.destinations(files, None)[0].destination.parent
    replaced = matcher.destinations(files, old)[0].destination.parent
    assert (kept != DESTINATION, replaced, [a.id for a in library.albums()]) == (
        True,
        DESTINATION,
        [old],
    )


def test_the_destinations_of_a_replacement_leave_the_album_for_later_folders(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    _, matcher = _scratch(beets_env, tmp_path)
    _ = matcher.match(_folder(beets_env), "rel-drumming")
    _ = matcher.destinations(matcher.preview(), old)
    later = matcher.match(_folder(beets_env), "rel-drumming")
    assert isinstance(later, MatchReport)
    assert [album.id for album in later.duplicates] == [old]


def test_preview_without_a_match_raises(beets_env: BeetsEnv, tmp_path: Path) -> None:
    _, matcher = _scratch(beets_env, tmp_path)
    with pytest.raises(LibraryError):
        _ = matcher.preview()


DRUMMING_GROUP = "group:drumming"
ON_VINYL = Version("rel-other", ('12" Vinyl',))
ON_CD = Version("rel-drumming", ("CD",))


@pytest.mark.parametrize(
    ("versions", "limit", "expected"),
    [
        ((ON_VINYL, ON_CD), 10, ["rel-drumming", "rel-other"]),
        ((ON_CD, ON_VINYL), 1, ["rel-drumming"]),
        (
            (Version("rel-drumming", ("Vinyl",)), Version("rel-other", ("File",))),
            1,
            ["rel-other"],
        ),
    ],
    ids=["every-release-scored", "sided-media-last", "limit-keeps-digital-first"],
)
def test_a_group_id_matches_against_the_releases_of_the_group(
    beets_env: BeetsEnv,
    tmp_path: Path,
    versions: tuple[Version, ...],
    limit: int,
    expected: list[str],
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING, OTHER]))
    groups = GroupLookup(FakeGroups({"drumming": versions}), limit)
    _, matcher = _scratch(beets_env, tmp_path, groups=groups)
    report = matcher.match(_folder(beets_env), DRUMMING_GROUP)
    assert isinstance(report, MatchReport)
    assert [c.release_id for c in report.candidates] == expected


@pytest.mark.parametrize(
    ("listed", "failed"),
    [({}, ("FakeSource",)), ({"drumming": ()}, ())],
    ids=["group-lookup-fails", "group-without-releases"],
)
def test_a_group_whose_releases_are_not_listed_matches_nothing(
    beets_env: BeetsEnv,
    tmp_path: Path,
    listed: dict[str, tuple[Version, ...]],
    failed: tuple[str, ...],
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    groups = GroupLookup(FakeGroups(listed), limit=10)
    _, matcher = _scratch(beets_env, tmp_path, groups=groups)
    outcome = matcher.match(_folder(beets_env), DRUMMING_GROUP)
    assert isinstance(outcome, NoMatch)
    assert outcome.failed_sources == failed


CASSETTE = Version("rel-cassette", ("Cassette",))


@pytest.mark.parametrize(
    ("extra", "listed", "expected"),
    [
        ({"releasegroup_id": "g1"}, {"g1": (CASSETTE, ON_VINYL)}, True),
        ({"releasegroup_id": "g1"}, {"g1": (CASSETTE, ON_CD)}, False),
        ({"releasegroup_id": "g1"}, {"g1": source_error("timed out")}, False),
        ({"media": "Cassette"}, {}, True),
        ({"media": "Digital Media"}, {}, False),
        ({}, {}, False),
    ],
    ids=[
        "group-only-sided",
        "group-also-on-cd",
        "group-not-listed",
        "no-group-cassette",
        "no-group-digital",
        "no-group-no-media",
    ],
)
def test_a_match_is_sided_when_every_release_of_its_group_has_sides(
    beets_env: BeetsEnv,
    tmp_path: Path,
    extra: dict[str, str],
    listed: dict[str, tuple[Version, ...] | SourceFailure],
    *,
    expected: bool,
) -> None:
    release = DRUMMING.model_copy(update={"extra": extra})
    beets_env.write_releases(FakeCatalog(releases=[release]))
    config["paths"]["default"].set("$albumartist/$album/$sided $title")
    groups = GroupLookup(FakeGroups(listed), limit=10)
    _, matcher = _scratch(beets_env, tmp_path, groups=groups)
    report = matcher.match(_folder(beets_env), "rel-drumming")
    assert isinstance(report, MatchReport)
    planned = matcher.destinations(matcher.preview(), None)
    assert (report.sided, planned[0].destination.name) == (
        expected,
        f"{expected} Part I.flac",
    )
