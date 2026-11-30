from dataclasses import replace
from pathlib import Path

import pytest

from beets_manager.importing.proposals import (
    GenreProposal,
    Tally,
    failure_reason,
    missing_note,
    most_common,
    proposed_genres,
    replacement_target,
)
from beets_manager.library.backend import Candidate, MatchReport, ReleaseTrack
from beets_manager.library.records import AlbumRecord, ItemRecord
from tests.fakes import album_record

LIBRARY = Path("/lib")
OLD_FOLDER = LIBRARY / "Old Artist/replacing"
OLD = album_record(7, "Old Artist", "Replacing", OLD_FOLDER)
BEST = Candidate(
    release_id="rel-1",
    artist="A",
    album="B",
    year=2001,
    source="MusicBrainz",
    tracks=2,
    similarity=0.9,
)
REPORT = MatchReport(
    candidates=(BEST,),
    tracks=(),
    unmatched_files=0,
    tag_genres=(),
    existing=(),
    duplicates=(),
    duplicate_key=("A", "B"),
    minimum_similarity=0.75,
)


def _tracks(*spec: tuple[int, int, str, bool]) -> tuple[ReleaseTrack, ...]:
    return tuple(
        ReleaseTrack(disc, number, title, matched)
        for disc, number, title, matched in spec
    )


@pytest.mark.parametrize(
    ("tracks", "expected"),
    [
        (_tracks((1, 1, "One", True), (1, 2, "Two", True)), ""),
        (
            _tracks(
                (1, 1, "One", True), (1, 2, "Two", True), (1, 3, "100% $5 {x}", False)
            ),
            "missing 1 of 3: #3 100% $5 {x}",
        ),
        (
            _tracks((1, 1, "A", True), (1, 2, "B", False), (2, 1, "C", True)),
            "missing 1 of 3: #1-2 B",
        ),
        (
            _tracks((1, 1, "A", True), (2, 1, "B", False), (2, 2, "C", False)),
            "missing 2 of 3: disc 2 (2 tracks)",
        ),
        (_tracks((1, 1, "A", False)), "missing 1 of 1: #1 A"),
    ],
)
def test_missing_note(tracks: tuple[ReleaseTrack, ...], expected: str) -> None:
    assert missing_note(tracks) == expected


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([], Tally("", 0)),
        (["", ""], Tally("", 0)),
        (["noise", "", "drone", "noise"], Tally("noise", 3)),
    ],
)
def test_most_common(values: list[str], expected: Tally) -> None:
    assert most_common(values) == expected


def _with_genres(album: AlbumRecord, *genres: str) -> AlbumRecord:
    return album.model_copy(update={"genres": genres})


@pytest.mark.parametrize(
    ("tags", "albums", "expected"),
    [
        (("Drone", "Noise"), [], GenreProposal(("Drone", "Noise"), "the files' tags")),
        (
            (),
            [_with_genres(OLD, "Noise"), _with_genres(OLD, "Drone", "Noise")],
            GenreProposal(("Noise", "Drone"), "albums by A"),
        ),
        ((), [], GenreProposal((), "albums by A")),
    ],
)
def test_proposed_genres(
    tags: tuple[str, ...], albums: list[AlbumRecord], expected: GenreProposal
) -> None:
    assert proposed_genres(tags, albums, "A") == expected


def _item(item_id: int, path: Path) -> ItemRecord:
    return ItemRecord(
        id=item_id, album_id=7, path=path, title="t", disc=1, track=item_id
    )


ONE_FOLDER = [_item(1, OLD_FOLDER / "01.mp3"), _item(2, OLD_FOLDER / "02.mp3")]


@pytest.mark.parametrize(
    ("existing", "duplicates", "items", "expected"),
    [
        ((OLD,), (), ONE_FOLDER, OLD),
        ((), (OLD,), ONE_FOLDER, OLD),
        ((OLD,), (OLD,), ONE_FOLDER, OLD),
        ((), (), ONE_FOLDER, None),
        ((OLD,), (album_record(8, "X", "Y", LIBRARY / "X/Y"),), ONE_FOLDER, None),
        ((OLD.model_copy(update={"archive": True}),), (), ONE_FOLDER, None),
        ((OLD,), (), [*ONE_FOLDER, _item(3, LIBRARY / "Elsewhere/03.mp3")], None),
        ((OLD,), (), [_item(1, Path("/outside/01.mp3"))], None),
        ((OLD,), (), [_item(1, LIBRARY / "01.mp3")], None),
    ],
)
def test_replacement_target(
    existing: tuple[AlbumRecord, ...],
    duplicates: tuple[AlbumRecord, ...],
    items: list[ItemRecord],
    expected: AlbumRecord | None,
) -> None:
    report = replace(REPORT, existing=existing, duplicates=duplicates)
    assert replacement_target(report, lambda _: items, LIBRARY) == expected


@pytest.mark.parametrize(
    ("report", "forced", "replaced", "expected"),
    [
        (REPORT, False, None, None),
        (
            replace(REPORT, candidates=(replace(BEST, similarity=0.5),)),
            False,
            None,
            "best match 50.0% is below 75%",
        ),
        (
            replace(REPORT, candidates=(replace(BEST, similarity=0.5),)),
            True,
            None,
            None,
        ),
        (
            replace(REPORT, unmatched_files=2),
            True,
            None,
            "2 files match no track of the release",
        ),
        (
            replace(REPORT, existing=(OLD,)),
            False,
            None,
            "the release is already in the library at /lib/Old Artist/replacing",
        ),
        (
            replace(REPORT, duplicates=(OLD,)),
            False,
            None,
            "beets would skip it as a duplicate of /lib/Old Artist/replacing",
        ),
        (replace(REPORT, existing=(OLD,), duplicates=(OLD,)), False, OLD, None),
    ],
)
def test_failure_reason(
    report: MatchReport,
    *,
    forced: bool,
    replaced: AlbumRecord | None,
    expected: str | None,
) -> None:
    assert failure_reason(report, forced=forced, replaced=replaced) == expected
