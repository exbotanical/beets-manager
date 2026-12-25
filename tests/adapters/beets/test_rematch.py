import os
from typing import TYPE_CHECKING

import pytest
from beets.library import Item

from beets_manager.core.lookup.groups import GroupLookup, Version
from beets_manager.core.lookup.sources import Sources
from tests.audio import vorbis_comments, write_flac
from tests.plugins.fakesource import FakeCatalog, FakeRelease, FakeTrack
from tests.sources import DISCOGS_SOURCES, TEST_SOURCES, FakeGroups, source_error

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.adapters.beets.rematch import BeetsRematcher
    from beets_manager.core.library.backend import SourceFailure
    from beets_manager.core.library.rematch import AlbumRematch
    from tests.beets_env import BeetsEnv

TITLES = ("Drums", "Marimbas")
VINYL = Version("rel-vinyl", ('12" Vinyl',))
CD = Version("rel-cd", ("CD",))
CASSETTE = Version("rel-tape", ("Cassette",))


def _release(album_id: str, titles: tuple[str, ...] = TITLES) -> FakeRelease:
    return FakeRelease(
        album_id=album_id,
        artist="Steve Reich",
        album="Drumming",
        year=1974,
        genres=["Minimal"],
        tracks=[
            FakeTrack(title=title, medium_index=number)
            for number, title in enumerate(titles, start=1)
        ],
        extra={"media": "CD"},
    )


def _add_album(env: BeetsEnv, media: str = '12" Vinyl', *, files: bool = False) -> int:
    """Add the vinyl Drumming of release rel-vinyl, in group g1, as A1 and A2."""
    library = env.beets_library()
    folder = env.music / "Old"
    items: list[Item] = []
    for number, title in enumerate(TITLES, start=1):
        path = folder / f"A{number} {title}.flac"
        if files:
            write_flac(path, {"TITLE": title})
        items.append(
            Item(
                path=os.fsencode(path),
                title=title,
                track=number,
                track_alt=f"A{number}",
                artist="Steve Reich",
                albumartist="Steve Reich",
                album="Drumming",
                year=1974,
                media=media,
                mb_albumid="rel-vinyl",
                mb_releasegroupid="g1",
                data_source="FakeSource",
                genres=["Minimalism"],
                format="FLAC",
            )
        )
    album = library.add_album(items)
    album["category"] = "other"
    album["data_source"] = "FakeSource"
    album.store(inherit=True)
    assert album.id is not None
    return album.id


def _rematcher(
    env: BeetsEnv, listed: dict[str, tuple[Version, ...] | SourceFailure]
) -> BeetsRematcher:
    groups = GroupLookup(FakeGroups(listed), limit=10)
    library, rematcher = env.runtime.open_rematcher(
        Sources.of(TEST_SOURCES), groups, None
    )
    env.owns(library)
    return rematcher


def _outcome(result: AlbumRematch) -> tuple[bool | None, str | None, bool]:
    after = None if result.release is None else result.release.after
    return result.sided, after, bool(result.review)


@pytest.mark.parametrize(
    ("listed", "releases", "keep", "expected"),
    [
        (
            {"g1": (VINYL, CD)},
            [_release("rel-cd")],
            False,
            (False, "FakeSource rel-cd (CD)", False),
        ),
        ({"g1": (VINYL, CD)}, [_release("rel-cd")], True, (False, None, False)),
        ({"g1": (VINYL, CASSETTE)}, [], False, (True, None, False)),
        (
            {"g1": (VINYL, CD)},
            [_release("rel-cd", (*TITLES, "Glockenspiels"))],
            False,
            (False, None, True),
        ),
        (
            {"g1": (VINYL, CD)},
            [_release("rel-cd", TITLES[::-1])],
            False,
            (False, None, True),
        ),
        ({"g1": (VINYL, CD)}, [], False, (False, None, True)),
        ({"g1": source_error("timed out")}, [], False, (None, None, True)),
    ],
    ids=[
        "vinyl-rematched-to-cd",
        "kept-release",
        "only-sided-releases",
        "cd-adds-a-track",
        "cd-reorders-tracks",
        "cd-not-found",
        "group-not-listed",
    ],
)
def test_a_sided_release_is_rematched_to_a_release_of_its_group_without_sides(
    beets_env: BeetsEnv,
    listed: dict[str, tuple[Version, ...] | SourceFailure],
    releases: list[FakeRelease],
    *,
    keep: bool,
    expected: tuple[bool | None, str | None, bool],
) -> None:
    beets_env.write_releases(FakeCatalog(releases=releases))
    album_id = _add_album(beets_env)
    result = _rematcher(beets_env, listed).rematch(album_id, keep=keep, write=False)
    assert _outcome(result) == expected


def test_an_album_whose_release_has_no_sides_is_not_rematched(
    beets_env: BeetsEnv,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[_release("rel-cd")]))
    album_id = _add_album(beets_env, media="CD")
    result = _rematcher(beets_env, {"g1": (VINYL, CD)}).rematch(
        album_id, keep=False, write=False
    )
    assert _outcome(result) == (False, None, False)


def test_a_rematch_keeps_the_sheet_fields_and_moves_the_written_files(
    beets_env: BeetsEnv,
) -> None:
    beets_env.write_releases(FakeCatalog(releases=[_release("rel-cd")]))
    album_id = _add_album(beets_env, files=True)
    result = _rematcher(beets_env, {"g1": (VINYL, CD)}).rematch(
        album_id, keep=False, write=True
    )
    album = beets_env.open().album(album_id)
    assert album is not None
    destinations = [move.destination for move in result.moves]
    assert (
        album.mb_albumid,
        album.genres,
        album.category,
        [path.name for path in destinations],
        [vorbis_comments(path).get("musicbrainz_albumid") for path in destinations],
        any(move.source.exists() for move in result.moves),
    ) == (
        "rel-cd",
        ("Minimalism",),
        "other",
        ["01 Drums.flac", "02 Marimbas.flac"],
        [["rel-cd"], ["rel-cd"]],
        False,
    )


def test_a_dry_run_changes_no_file(beets_env: BeetsEnv, tmp_path: Path) -> None:
    beets_env.write_releases(FakeCatalog(releases=[_release("rel-cd")]))
    album_id = _add_album(beets_env, files=True)
    groups = GroupLookup(FakeGroups({"g1": (VINYL, CD)}), limit=10)
    library, rematcher = beets_env.runtime.open_rematcher(
        Sources.of(TEST_SOURCES), groups, tmp_path
    )
    beets_env.owns(library)
    result = rematcher.rematch(album_id, keep=False, write=False)
    live = beets_env.open().album(album_id)
    assert live is not None
    assert (
        result.release is not None,
        all(move.source.exists() for move in result.moves),
        live.mb_albumid,
        library.album(album_id) is not None,
    ) == (True, True, "rel-vinyl", True)


def test_a_source_that_stores_no_group_is_asked_for_the_release_s_group(
    beets_env: BeetsEnv,
) -> None:
    vinyl = _release("101").model_copy(
        update={"extra": {"media": "Vinyl", "releasegroup_id": "g1"}}
    )
    catalog = FakeCatalog(releases=[vinyl, _release("102")], integer_ids=True)
    beets_env.write_releases(catalog)
    album_id = _add_album(beets_env)
    album = beets_env.beets_library().get_album(album_id)
    assert album is not None
    album["discogs_albumid"] = 101
    album["mb_releasegroupid"] = ""
    album.store(inherit=True)
    versions = (Version("101", ("Vinyl",)), Version("102", ("CD",)))
    groups = GroupLookup(FakeGroups({"g1": versions}), limit=10)
    library, rematcher = beets_env.runtime.open_rematcher(
        Sources.of(DISCOGS_SOURCES), groups, None
    )
    beets_env.owns(library)
    result = rematcher.rematch(album_id, keep=False, write=False)
    assert _outcome(result) == (False, "FakeSource 102 (CD)", False)


def _poorly_named(album_id: str) -> FakeRelease:
    return _release(album_id).model_copy(update={"album": "Unrelated Title Entirely"})


@pytest.mark.parametrize(
    ("release_id", "listed", "releases", "expected"),
    [
        (
            "group:g1",
            {"g1": (VINYL, CD)},
            [_release("rel-cd")],
            (False, "FakeSource rel-cd (CD)", False),
        ),
        (
            "group:g1",
            {"g1": (VINYL, CASSETTE)},
            [_release("rel-vinyl").model_copy(update={"extra": {"media": "Vinyl"}})],
            (True, "FakeSource rel-vinyl (Vinyl)", False),
        ),
        (
            "rel-cd",
            {},
            [_poorly_named("rel-cd")],
            (False, "FakeSource rel-cd (CD)", False),
        ),
        (
            "rel-cd",
            {},
            [_release("rel-cd", (*TITLES, "Glockenspiels"))],
            (None, None, True),
        ),
        ("group:g1", {"g1": source_error("timed out")}, [], (None, None, True)),
        ("group:g1", {"g1": ()}, [], (None, None, True)),
    ],
    ids=[
        "group-digital-first",
        "group-only-sided",
        "release-at-any-similarity",
        "release-adds-a-track",
        "group-not-listed",
        "group-without-releases",
    ],
)
def test_an_id_rematches_against_its_release_or_the_releases_of_its_group(
    beets_env: BeetsEnv,
    release_id: str,
    listed: dict[str, tuple[Version, ...] | SourceFailure],
    releases: list[FakeRelease],
    expected: tuple[bool | None, str | None, bool],
) -> None:
    beets_env.write_releases(FakeCatalog(releases=releases))
    album_id = _add_album(beets_env)
    result = _rematcher(beets_env, listed).rematch_to(album_id, release_id, write=False)
    assert _outcome(result) == expected
