from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.errors import LibraryError
from beets_manager.library.backend import (
    AssignedFile,
    Candidate,
    MatchReport,
    NoMatch,
    PlannedFile,
    Track,
)
from beets_manager.lookup.sources import SOURCES, Sources
from tests.audio import write_flac
from tests.beets_env import AlbumSpec
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack
from tests.sources import DISCOGS_SOURCES, TEST_SOURCES

if TYPE_CHECKING:
    from beets_manager.adapter.beets.matcher import BeetsMatcher
    from beets_manager.library.backend import LibraryBackend
    from beets_manager.lookup.sources import MetadataSource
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


def _folder(env: BeetsEnv, genres: str = "Minimalism") -> list[Path]:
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
                "ALBUM": "Drumming",
                "GENRE": genres,
            },
        )
    return files


def _scratch(
    env: BeetsEnv, tmp_path: Path, sources: Sources | None = None
) -> tuple[LibraryBackend, BeetsMatcher]:
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    return env.runtime.open_scratch(scratch, sources or Sources.of(TEST_SOURCES))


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
        matcher.preview(None),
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
        (
            PlannedFile(source=files[0], destination=DESTINATION / "01 Part I.flac"),
            PlannedFile(source=files[1], destination=DESTINATION / "02 Part II.flac"),
        ),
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
SOURCE_ERROR = "metadata source error:"
REFUSED = "connection refused"


@pytest.mark.parametrize(
    ("catalog", "release_id", "expected"),
    [
        (FakeCatalog(), "rel-drumming", NoMatch("no candidates")),
        (FakeCatalog(), None, NoMatch("no candidates")),
        (
            UNREACHABLE,
            "rel-drumming",
            NoMatch(
                f"{SOURCE_ERROR} Error in 'FakeSource.albums_for_ids': {REFUSED}",
                FAILED,
            ),
        ),
        (
            UNREACHABLE,
            None,
            NoMatch(f"{SOURCE_ERROR} Error searching FakeSource: {REFUSED}", FAILED),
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
    assert matcher.match(_folder(beets_env), "rel-drumming") == NoMatch("no candidates")


def test_unreadable_file_is_an_error(beets_env: BeetsEnv, tmp_path: Path) -> None:
    folder = tmp_path / "broken"
    folder.mkdir()
    _ = (folder / "01.flac").write_text("not audio")
    _, matcher = _scratch(beets_env, tmp_path)
    outcome = matcher.match([folder / "01.flac"], None)
    assert isinstance(outcome, NoMatch)
    assert outcome.reason.startswith("error: ")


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


def test_preview_of_a_replacement_drops_the_disambiguation(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    library, matcher = _scratch(beets_env, tmp_path)
    _ = matcher.match(_folder(beets_env), "rel-drumming")
    kept = matcher.preview(None)[0].destination.parent
    _ = matcher.match(_folder(beets_env), "rel-drumming")
    replaced = matcher.preview(old)[0].destination.parent
    assert (kept != DESTINATION, replaced, [a.id for a in library.albums()]) == (
        True,
        DESTINATION,
        [old],
    )


def test_a_replacement_preview_leaves_the_album_for_later_folders(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[DRUMMING]))
    old = beets_env.add_album(
        AlbumSpec("Steve Reich", "Drumming", beets_env.music / "Old", year=1971)
    )
    _, matcher = _scratch(beets_env, tmp_path)
    _ = matcher.match(_folder(beets_env), "rel-drumming")
    _ = matcher.preview(old)
    later = matcher.match(_folder(beets_env), "rel-drumming")
    assert isinstance(later, MatchReport)
    assert [album.id for album in later.duplicates] == [old]


def test_preview_without_a_match_raises(beets_env: BeetsEnv, tmp_path: Path) -> None:
    _, matcher = _scratch(beets_env, tmp_path)
    with pytest.raises(LibraryError):
        _ = matcher.preview(None)
