from dataclasses import replace
from pathlib import Path

import pytest

from beets_manager.core.albums.album import Proposed
from beets_manager.core.albums.proposals import (
    BelowThreshold,
    Blockers,
    GenreSource,
    LibraryAlbums,
    ManyBlocking,
    OutsideLibrary,
    Relation,
    SplitAlbum,
    Tally,
    Unreplaceable,
    album_proposals,
    artist_genres,
    candidate_summary,
    describe_candidate,
    match_failure,
    missing_note,
    most_common,
    proposed_category,
    proposed_genres,
    replacement_target,
)
from beets_manager.core.albums.vocabulary import Vocabulary
from beets_manager.core.config.loader import load_settings
from beets_manager.core.library.backend import Candidate, MatchReport, Track
from beets_manager.core.library.records import AlbumRecord, ItemRecord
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
    assigned=(),
    unassigned=(),
    tag_genres=(),
    release_genres=(),
    existing=(),
    duplicates=(),
    duplicate_fields=("albumartist", "album"),
    duplicate_key=("A", "B"),
    release_field="mb_albumid",
    minimum_similarity=0.75,
)


def _tracks(*spec: tuple[int, int, str, bool]) -> tuple[Track, ...]:
    """Return the tracks of ``spec``; its last field tells that a track has a file."""
    return tuple(
        Track(disc=disc, number=number, title=title) for disc, number, title, _ in spec
    )


def _missing(*spec: tuple[int, int, str, bool]) -> tuple[Track, ...]:
    return tuple(
        track
        for track, (*_, present) in zip(_tracks(*spec), spec, strict=True)
        if not present
    )


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        (((1, 1, "One", True), (1, 2, "Two", True)), ""),
        (
            ((1, 1, "One", True), (1, 2, "Two", True), (1, 3, "100% $5 {x}", False)),
            "missing 1 of 3: #3 100% $5 {x}",
        ),
        (
            ((1, 1, "A", True), (1, 2, "B", False), (2, 1, "C", True)),
            "missing 1 of 3: #1-2 B",
        ),
        (
            ((1, 1, "A", True), (2, 1, "B", False), (2, 2, "C", False)),
            "missing 2 of 3: disc 2 (2 tracks)",
        ),
        (((1, 1, "A", False),), "missing 1 of 1: #1 A"),
    ],
)
def test_missing_note(
    spec: tuple[tuple[int, int, str, bool], ...], expected: str
) -> None:
    assert missing_note(_tracks(*spec), _missing(*spec)) == expected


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


def _categorized(album_id: int, category: str, *genres: str) -> AlbumRecord:
    album = album_record(album_id, "X", f"Y{album_id}", LIBRARY / f"X/{album_id}")
    return album.model_copy(update={"category": category, "genres": genres})


CATEGORY_NAMES = load_settings(None).vocabulary.category_names
LIBRARY_ALBUMS = [
    _categorized(1, "Rock", "Krautrock", "No Wave"),
    _categorized(2, "Rock", "Post-Punk", "No Wave"),
    _categorized(3, "Electronic", "Drone", "Dark Ambient", "Krautrock"),
    _categorized(4, "Contemporary Experimental", "Drone", "Musique Concrète"),
    _categorized(5, "Pop", "Synth Pop"),
]
VOCABULARY = Vocabulary.of(LIBRARY_ALBUMS, CATEGORY_NAMES, ())
DENYING = Vocabulary.of(
    LIBRARY_ALBUMS, CATEGORY_NAMES, ("Electronica", "No Wave", "Avantgarde")
)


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
        # The library's spelling replaces any case, hyphen, or "&"; blanks are dropped.
        (
            _sources(release=("DARK AMBIENT", " ", ""), tags=(" drone ", "synth-pop")),
            _proposed(
                ("Dark Ambient", "release"), ("Drone", "tags"), ("Synth Pop", "tags")
            ),
        ),
        # A genre no library album has takes Title Case.
        (
            _sources(
                release=("footwork jungle", "dance-punk"), tags=("rock in opposition",)
            ),
            _proposed(
                ("Footwork Jungle", "release"),
                ("Dance-Punk", "release"),
                ("Rock in Opposition", "tags"),
            ),
        ),
        # A genre that names a category, configured or in the library, is dropped.
        (
            _sources(
                release=("electronic", "Krautrock", "Hip-Hop", "experimental"),
                tags=("Contemporary Experimental", "electronic music", "post punk"),
            ),
            _proposed(("Krautrock", "release"), ("Post-Punk", "tags")),
        ),
        (_sources(release=(), tags=()), ()),
    ],
    ids=["ranked", "spelled", "title-case", "category-names", "none"],
)
def test_proposed_genres(
    sources: list[GenreSource], expected: tuple[Proposed, ...]
) -> None:
    assert proposed_genres(sources, VOCABULARY) == expected


ARTIST = Proposed(value="Jazz", source="albums by A")
NO_ARTIST = None
RELEASE = "the MusicBrainz release's"
TAGS = "the files'"


@pytest.mark.parametrize(
    ("artist", "hints", "genres", "expected"),
    [
        # The artist's albums rank first, even with a category outside the library.
        (ARTIST, {RELEASE: ("rock",)}, ("No Wave",), ARTIST),
        # Then the library albums that share the proposed genres, ahead of the hints;
        # each library album counts once per proposed genre that it has.
        (
            NO_ARTIST,
            {RELEASE: ("electronic",)},
            ("Krautrock", "Drone", "No Wave"),
            Proposed(value="Rock", source="library albums with Krautrock, No Wave"),
        ),
        # A tie goes to the category of more library albums: Rock has 2, Electronic 1.
        (
            NO_ARTIST,
            {},
            ("Krautrock",),
            Proposed(value="Rock", source="library albums with Krautrock"),
        ),
        # Then to the category that sorts first, whatever the library order.
        (
            NO_ARTIST,
            {},
            ("Drone",),
            Proposed(
                value="Contemporary Experimental", source="library albums with Drone"
            ),
        ),
        # Without a shared genre, the most frequent category that the hints name.
        (
            NO_ARTIST,
            {RELEASE: ("electronic", "rock"), TAGS: ("Rock", "pop")},
            ("Footwork Jungle",),
            Proposed(value="Rock", source="the MusicBrainz release's genre rock"),
        ),
        # The release's genre wins a tie with the files' genre.
        (
            NO_ARTIST,
            {RELEASE: ("experimental",), TAGS: ("Electronic",)},
            (),
            Proposed(
                value="Contemporary Experimental",
                source="the MusicBrainz release's genre experimental",
            ),
        ),
        # A named category that the library lacks is passed over.
        (
            NO_ARTIST,
            {RELEASE: ("krautrock", "jazz"), TAGS: (" pop ",)},
            (),
            Proposed(value="Pop", source="the files' genre pop"),
        ),
        (
            NO_ARTIST,
            {TAGS: ("jazz", "hip hop")},
            ("Footwork Jungle",),
            NO_ARTIST,
        ),
    ],
    ids=[
        "artist",
        "shared",
        "shared-tie-albums",
        "shared-tie-name",
        "named",
        "named-tie",
        "named-not-in-library",
        "none",
    ],
)
def test_proposed_category(
    artist: Proposed | None,
    hints: dict[str, tuple[str, ...]],
    genres: tuple[str, ...],
    expected: Proposed | None,
) -> None:
    sources = [GenreSource(name, values) for name, values in hints.items()]
    proposed = _proposed(*((genre, "release") for genre in genres))
    assert proposed_category(artist, sources, proposed, VOCABULARY) == expected


def _by_artist(*genres: str) -> list[AlbumRecord]:
    return [_with_genres(album_record(9, "A", "Earlier", LIBRARY / "A/E"), *genres)]


@pytest.mark.parametrize(
    ("release", "by_artist", "tags", "expected"),
    [
        (
            ("Electronica", "Drone"),
            (),
            (),
            (_proposed(("Drone", "MusicBrainz release")), ("Electronica",)),
        ),
        (
            (),
            ("electronica", "Drone"),
            (),
            (_proposed(("Drone", "albums by A")), ("Electronica",)),
        ),
        (
            ("Drone",),
            (),
            (" ÉLECTRONICA ", "Electronic Jazz"),
            (
                _proposed(
                    ("Drone", "MusicBrainz release"),
                    ("Electronic Jazz", "the files' tags"),
                ),
                ("ÉLECTRONICA",),
            ),
        ),
        # A spelling of a denied genre with other hyphens and case is denied.
        (("no-wave", "Avant-Garde"), (), (), ((), ("No-Wave", "Avant-Garde"))),
        # Five genres are proposed once the denied ones are gone.
        (
            ("a", "Electronica", "b", "c"),
            (),
            ("d", "e", "f"),
            (
                _proposed(
                    ("A", "MusicBrainz release"),
                    ("B", "MusicBrainz release"),
                    ("C", "MusicBrainz release"),
                    ("D", "the files' tags"),
                    ("E", "the files' tags"),
                ),
                ("Electronica",),
            ),
        ),
        (("Drone",), (), (), (_proposed(("Drone", "MusicBrainz release")), ())),
    ],
    ids=["release", "artist", "tags", "spelling-variant", "limited", "none-denied"],
)
def test_album_proposals_leave_out_denied_genres(
    release: tuple[str, ...],
    by_artist: tuple[str, ...],
    tags: tuple[str, ...],
    expected: tuple[tuple[Proposed, ...], tuple[str, ...]],
) -> None:
    artist = _by_artist(*by_artist) if by_artist else []
    proposals = album_proposals(BEST, LibraryAlbums(artist), release, tags, DENYING)
    assert (proposals.genres, proposals.denied) == expected


@pytest.mark.parametrize(
    ("release", "tags"),
    [
        # The library albums that share "No Wave" are Rock.
        (("No Wave",), ()),
        # "electronic" names the category Electronic.
        (("Electronica",), ("electronic",)),
        # The sixth genre is not among the genres that the category comes from.
        (("a", "b", "c", "d", "e", "Krautrock"), ()),
    ],
    ids=["shared", "named", "first-five"],
)
def test_denied_genres_leave_the_proposed_category_as_it_is(
    release: tuple[str, ...], tags: tuple[str, ...]
) -> None:
    none = LibraryAlbums(())
    allowed = album_proposals(BEST, none, release, tags, VOCABULARY).category
    assert album_proposals(BEST, none, release, tags, DENYING).category == allowed


REPLACED_ALBUM = _with_genres(
    album_record(9, "A", "B", LIBRARY / "A/B"), "Avant Rock", "Gothic Rock"
).model_copy(update={"category": "Rock"})
EARLIER = _with_genres(album_record(10, "A", "Earlier", LIBRARY / "A/E"), "Art Rock")


@pytest.mark.parametrize(
    ("replaced", "expected"),
    [
        (
            REPLACED_ALBUM,
            (
                ("Rock", "the album it replaces"),
                _proposed(
                    ("Avant Rock", "the album it replaces"),
                    ("Gothic Rock", "the album it replaces"),
                    ("Math Rock", "MusicBrainz release"),
                    ("Art Rock", "albums by A"),
                ),
            ),
        ),
        (
            REPLACED_ALBUM.model_copy(update={"category": "", "genres": ()}),
            (
                ("Pop", "albums by A"),
                _proposed(
                    ("Math Rock", "MusicBrainz release"),
                    ("Art Rock", "albums by A"),
                ),
            ),
        ),
    ],
    ids=["its-own", "none-of-its-own"],
)
def test_a_replaced_album_proposes_its_category_and_genres_first(
    replaced: AlbumRecord,
    expected: tuple[tuple[str, str], tuple[Proposed, ...]],
) -> None:
    by_artist = [EARLIER.model_copy(update={"category": "Pop"}), replaced]
    albums = LibraryAlbums(by_artist, replaced)
    proposals = album_proposals(BEST, albums, ("Math Rock",), (), VOCABULARY)
    proposed = proposals.category
    category = None if proposed is None else (proposed.value, proposed.source)
    assert (category, proposals.genres) == expected


def test_albums_by_the_artist_without_a_category_propose_no_category() -> None:
    albums = LibraryAlbums(_by_artist("Footwork Jungle"))
    proposals = album_proposals(BEST, albums, ("Footwork Jungle",), (), VOCABULARY)
    assert proposals.category is None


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
OTHER = album_record(8, "X", "Y", LIBRARY / "X/Y")
EXISTING, DUPLICATE = Relation.EXISTING, Relation.DUPLICATE


@pytest.mark.parametrize(
    ("existing", "duplicates", "items", "expected"),
    [
        ((OLD,), (), ONE_FOLDER, OLD),
        ((), (OLD,), ONE_FOLDER, OLD),
        ((OLD,), (OLD,), ONE_FOLDER, OLD),
        ((), (), ONE_FOLDER, None),
        (
            (OLD,),
            (OTHER,),
            ONE_FOLDER,
            ManyBlocking(albums=(OLD_FOLDER, LIBRARY / "X/Y")),
        ),
        (
            (OLD,),
            (),
            [*ONE_FOLDER, _item(3, LIBRARY / "Elsewhere/03.mp3")],
            SplitAlbum(album=OLD_FOLDER, relation=EXISTING, folders=2),
        ),
        ((), (OLD,), [], SplitAlbum(album=OLD_FOLDER, relation=DUPLICATE, folders=0)),
        (
            (OLD,),
            (),
            [_item(1, Path("/outside/01.mp3"))],
            OutsideLibrary(album=OLD_FOLDER, relation=EXISTING, library=LIBRARY),
        ),
        (
            (),
            (OLD,),
            [_item(1, LIBRARY / "01.mp3")],
            OutsideLibrary(album=OLD_FOLDER, relation=DUPLICATE, library=LIBRARY),
        ),
    ],
)
def test_replacement_target(
    existing: tuple[AlbumRecord, ...],
    duplicates: tuple[AlbumRecord, ...],
    items: list[ItemRecord],
    expected: AlbumRecord | Unreplaceable | None,
) -> None:
    blockers = Blockers(existing, duplicates)
    assert replacement_target(BEST, blockers, (), lambda _: items, LIBRARY) == expected


CASE_FOLDED = album_record(7, "a", "b.", OLD_FOLDER)
COMPATIBLE = album_record(7, "\N{FULLWIDTH LATIN CAPITAL LETTER A}", "B", OLD_FOLDER)
OTHER_TITLE = album_record(7, "A", "B 2", OLD_FOLDER)
SAME_NAME = SplitAlbum(album=OLD_FOLDER, relation=Relation.SAME_NAME, folders=0)


@pytest.mark.parametrize(
    ("album", "items", "expected"),
    [
        (CASE_FOLDED, ONE_FOLDER, CASE_FOLDED),
        (COMPATIBLE, ONE_FOLDER, COMPATIBLE),
        (OTHER_TITLE, ONE_FOLDER, None),
        (CASE_FOLDED, [], SAME_NAME),
    ],
    ids=["case-and-punctuation", "compatibility-form", "other-title", "unreplaceable"],
)
def test_an_album_of_the_same_name_blocks_the_release(
    album: AlbumRecord,
    items: list[ItemRecord],
    expected: AlbumRecord | Unreplaceable | None,
) -> None:
    target = replacement_target(
        BEST, Blockers((), ()), [album, OTHER], lambda _: items, LIBRARY
    )
    assert target == expected


@pytest.mark.parametrize(
    ("report", "forced", "expected"),
    [
        (REPORT, False, None),
        (
            replace(REPORT, candidates=(replace(BEST, similarity=0.5),)),
            False,
            BelowThreshold(similarity=0.5, threshold=0.75),
        ),
        (replace(REPORT, candidates=(replace(BEST, similarity=0.5),)), True, None),
        (replace(REPORT, candidates=(replace(BEST, similarity=0.75),)), False, None),
        (
            replace(REPORT, candidates=(replace(BEST, similarity=0.7499),)),
            False,
            BelowThreshold(similarity=0.7499, threshold=0.75),
        ),
    ],
    ids=["passes", "below", "forced", "at-threshold", "just-below"],
)
def test_match_failure(
    report: MatchReport, *, forced: bool, expected: BelowThreshold | None
) -> None:
    assert match_failure(report, forced=forced) == expected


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


@pytest.mark.parametrize(
    ("candidate", "expected"),
    [
        (BEST, "A - B (2001), 2 tracks"),
        (replace(BEST, tracks=1, year=None), "A - B, 1 track"),
    ],
    ids=["tracks", "one-track-undated"],
)
def test_candidate_summary(candidate: Candidate, expected: str) -> None:
    assert candidate_summary(candidate) == expected
