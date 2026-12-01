from dataclasses import replace
from pathlib import Path

import pytest

from beets_manager.importing.plan import Proposed
from beets_manager.importing.proposals import (
    GenreSource,
    Tally,
    Unreplaceable,
    artist_genres,
    describe_candidate,
    failure_reason,
    genre_spellings,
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
    release_genres=(),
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


def _sources(**genres: tuple[str, ...]) -> list[GenreSource]:
    return [GenreSource(name, values) for name, values in genres.items()]


def _proposed(*pairs: tuple[str, str]) -> tuple[Proposed, ...]:
    return tuple(Proposed(value=value, source=source) for value, source in pairs)


SPELLINGS = {"drone": "Drone", "dark ambient": "Dark Ambient"}


@pytest.mark.parametrize(
    ("sources", "expected"),
    [
        # Each source ranks ahead of the next; a repeated genre keeps its first source.
        (
            _sources(release=("Minimalism", "Drone"), tags=("drone", "Noise")),
            _proposed(
                ("Minimalism", "release"), ("Drone", "release"), ("Noise", "tags")
            ),
        ),
        # The library's spelling replaces any other case; blanks are dropped.
        (
            _sources(release=("DARK AMBIENT", " ", ""), tags=(" drone ",)),
            _proposed(("Dark Ambient", "release"), ("Drone", "tags")),
        ),
        # The first five genres only.
        (
            _sources(release=("a", "b", "c"), tags=("d", "e", "f")),
            _proposed(
                ("a", "release"),
                ("b", "release"),
                ("c", "release"),
                ("d", "tags"),
                ("e", "tags"),
            ),
        ),
        (_sources(release=(), tags=()), ()),
    ],
    ids=["ranked", "spelled", "limited", "none"],
)
def test_proposed_genres(
    sources: list[GenreSource], expected: tuple[Proposed, ...]
) -> None:
    assert proposed_genres(sources, SPELLINGS) == expected


def test_genre_spellings_take_the_spelling_of_most_albums() -> None:
    albums = [
        _with_genres(OLD, "Drone", "noise"),
        _with_genres(OLD, "drone", "Noise"),
        _with_genres(OLD, "drone"),
    ]
    assert genre_spellings(albums) == {"drone": "drone", "noise": "noise"}


def test_artist_genres_are_most_common_first() -> None:
    albums = [_with_genres(OLD, "Noise"), _with_genres(OLD, "Drone", "Noise")]
    assert artist_genres(albums) == ("Noise", "Drone")


def _item(item_id: int, path: Path) -> ItemRecord:
    return ItemRecord(
        id=item_id,
        album_id=7,
        path=path,
        title="t",
        disc=1,
        track=item_id,
        format="MP3",
    )


ONE_FOLDER = [_item(1, OLD_FOLDER / "01.mp3"), _item(2, OLD_FOLDER / "02.mp3")]
ARCHIVED = OLD.model_copy(update={"archive": True})
OTHER = album_record(8, "X", "Y", LIBRARY / "X/Y")
IS_IN = "the release is already in the library at /lib/Old Artist/replacing"
DUPLICATE = "beets would skip it as a duplicate of /lib/Old Artist/replacing"
CANNOT = ", which cannot be replaced, because its"
BOTH = "/lib/Old Artist/replacing, /lib/X/Y"


@pytest.mark.parametrize(
    ("existing", "duplicates", "items", "expected"),
    [
        ((OLD,), (), ONE_FOLDER, OLD),
        ((), (OLD,), ONE_FOLDER, OLD),
        ((OLD,), (OLD,), ONE_FOLDER, OLD),
        ((ARCHIVED,), (), ONE_FOLDER, ARCHIVED),
        ((), (), ONE_FOLDER, None),
        (
            (OLD,),
            (OTHER,),
            ONE_FOLDER,
            f"2 library albums block it, and only one can be replaced: {BOTH}",
        ),
        (
            (OLD,),
            (),
            [*ONE_FOLDER, _item(3, LIBRARY / "Elsewhere/03.mp3")],
            f"{IS_IN}{CANNOT} files are in 2 folders",
        ),
        (
            (),
            (OLD,),
            [],
            f"{DUPLICATE}{CANNOT} files are in 0 folders",
        ),
        (
            (OLD,),
            (),
            [_item(1, Path("/outside/01.mp3"))],
            f"{IS_IN}{CANNOT} folder is not a folder inside /lib",
        ),
        (
            (),
            (OLD,),
            [_item(1, LIBRARY / "01.mp3")],
            f"{DUPLICATE}{CANNOT} folder is not a folder inside /lib",
        ),
    ],
)
def test_replacement_target(
    existing: tuple[AlbumRecord, ...],
    duplicates: tuple[AlbumRecord, ...],
    items: list[ItemRecord],
    expected: AlbumRecord | str | None,
) -> None:
    report = replace(REPORT, existing=existing, duplicates=duplicates)
    target = replacement_target(report, lambda _: items, LIBRARY)
    found = target.reason if isinstance(target, Unreplaceable) else target
    assert found == expected


@pytest.mark.parametrize(
    ("report", "forced", "unreplaceable", "expected"),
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
            Unreplaceable("blocked"),
            "2 files match no track of the release",
        ),
        (replace(REPORT, existing=(OLD,)), False, Unreplaceable("blocked"), "blocked"),
    ],
)
def test_failure_reason(
    report: MatchReport,
    *,
    forced: bool,
    unreplaceable: Unreplaceable | None,
    expected: str | None,
) -> None:
    assert (
        failure_reason(report, forced=forced, unreplaceable=unreplaceable) == expected
    )


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        (BEST, "90.0%  A - B (2001), 2 tracks, MusicBrainz rel-1"),
        (
            replace(BEST, tracks=1, year=None),
            "90.0%  A - B, 1 track, MusicBrainz rel-1",
        ),
    ],
    ids=["tracks", "one-track-undated"],
)
def test_describe_candidate(candidate: Candidate, expected: str) -> None:
    assert describe_candidate(candidate) == expected
