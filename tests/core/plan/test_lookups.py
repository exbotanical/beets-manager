from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController

from beets_manager.actions.import_.admission import album_import
from beets_manager.core.albums.album import Replacement
from beets_manager.core.albums.vocabulary import Vocabulary
from beets_manager.core.library.backend import (
    AssignedFile,
    Candidate,
    MatchedFile,
    MatchReport,
    NoCandidates,
    NoMatch,
    PlannedFile,
    PlannedTags,
    SourceError,
    SourceFailed,
    SourceFailure,
    Track,
)
from beets_manager.core.lookup.sources import SOURCES, Sources
from beets_manager.core.plan.component import Result, Status, Store
from beets_manager.core.plan.components.lookups import (
    CompletenessComponent,
    CompletenessResult,
    LibraryComponent,
    LibraryResult,
    Lookup,
    MatchComponent,
    SourceErrors,
)
from beets_manager.core.plan.plan import (
    Blocked,
    NotRun,
    Plan,
    Skipped,
    judge,
    skip_none,
)
from beets_manager.core.plan.runner import ComponentRunner
from beets_manager.core.plan.store import ResultStore
from beets_manager.workflows.console.outcomes import failure_text, skip_text
from beets_manager.workflows.console.render import release_lines
from tests.core.plan.fakes import Counting, release
from tests.fakes import FakeLibrary, album_record

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from beets_manager.core.library.backend import ChosenFile, FieldValue, MatchOutcome
    from beets_manager.core.library.records import AlbumRecord
    from beets_manager.core.releases.release import Release

LIBRARY = Path("/music")
BEST = Candidate(
    release_id="rel-1",
    artist="A",
    album="B",
    year=2001,
    source="MusicBrainz",
    tracks=2,
    similarity=0.9,
)
TRACKS = (Track(disc=1, number=1, title="One"), Track(disc=1, number=2, title="Two"))


def _report(
    release_path: Path,
    *,
    candidates: tuple[Candidate, ...] = (BEST,),
    unassigned: tuple[Path, ...] = (),
    existing: tuple[AlbumRecord, ...] = (),
    duplicates: tuple[AlbumRecord, ...] = (),
) -> MatchReport:
    files = [release_path / "01.flac", release_path / "02.flac"]
    return MatchReport(
        candidates=candidates,
        assigned=tuple(
            AssignedFile(path=path, track=track)
            for path, track in zip(files, TRACKS, strict=True)
        ),
        unassigned=unassigned,
        tag_genres=(),
        release_genres=(),
        existing=existing,
        duplicates=duplicates,
        duplicate_fields=("albumartist", "album"),
        duplicate_key=("A", "B"),
        release_field="mb_albumid",
        minimum_similarity=0.75,
    )


@dataclass
class FakeMatcher:
    """Answers each release, by folder name, with its outcome; forced by ``--id``."""

    outcomes: Mapping[str, MatchOutcome]
    asked: list[str | None] = field(default_factory=list[str | None])

    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome:
        self.asked.append(release_id)
        return self.outcomes[files[0].parent.name]

    def preview(self) -> tuple[MatchedFile, ...]:
        tags = PlannedTags(normalized=(), raw=(), genres=())
        return (MatchedFile(source=Path("01.flac"), fields={}, tags=tags),)

    def destinations(
        self, files: Sequence[MatchedFile], replacing: int | None
    ) -> tuple[PlannedFile, ...]:
        """Place each file in A/B, or in a folder that names the album it replaces."""
        folder = Path("A/B" if replacing is None else f"A/B (replacing {replacing})")
        return tuple(
            PlannedFile(
                source=file.source,
                fields=file.fields,
                tags=file.tags,
                destination=folder / file.source.name,
            )
            for file in files
        )

    def chosen(
        self,
        files: Sequence[PlannedFile],
        fields: Mapping[str, FieldValue],
        replacing: int | None,
    ) -> tuple[ChosenFile, ...]:
        del files, fields, replacing
        return ()


@dataclass
class FakeCatalog:
    tracks_of: Mapping[str, tuple[Track, ...] | SourceFailure]

    def tracks(self, source: str, release_id: str) -> tuple[Track, ...] | SourceFailure:
        del source
        return self.tracks_of[release_id]


def _plans(
    tmp_path: Path,
    releases: Sequence[Release],
    lookup: Lookup,
    *,
    release_id: str | None = None,
    errors: SourceErrors | None = None,
) -> dict[str, Plan | Skipped]:
    components = [
        Counting("malware"),
        Counting("content"),
        MatchComponent(
            lookup=lambda: lookup,
            progress=ProgressState(),
            shutdown=ShutdownController(list[str]().append),
            errors=errors or SourceErrors(2),
            audio_extensions=frozenset({"flac"}),
            release_id=release_id,
        ),
        CompletenessComponent(lambda: lookup),
        LibraryComponent(lambda: lookup),
    ]
    stores = {
        Store.CHECKS: ResultStore(tmp_path / "checks"),
        Store.LOOKUPS: ResultStore(tmp_path / "lookups"),
    }
    runner = ComponentRunner(components, stores, ShutdownController(print))
    return {
        (p.path if isinstance(p, Skipped) else p.release.path).name: p
        for p in runner.run(releases)
    }


def _lookup(
    outcomes: Mapping[str, MatchOutcome],
    tracks: Mapping[str, tuple[Track, ...] | SourceFailure] | None = None,
    library: FakeLibrary | None = None,
) -> Lookup:
    return Lookup(
        library or FakeLibrary.of(LIBRARY, []),
        FakeMatcher(outcomes),
        FakeCatalog(tracks or {"rel-1": TRACKS}),
    )


def _shown(plan: Plan | Skipped, *names: str) -> tuple[str, ...]:
    """Return each component's state as the command line words it."""
    if isinstance(plan, Skipped):
        return (skip_text(plan.reason),)
    shown: list[str] = []
    for name in names:
        state = plan.states[name]
        match state:
            case Blocked(by=by):
                shown.append(f"blocked by {by}")
            case NotRun():
                shown.append("not run")
            case Result():
                shown.append(f"{state.status.value}: {failure_text(state)}")
    return tuple(shown)


LOOKUPS = ("match", "completeness", "library")


def test_a_release_that_fits_passes_every_lookup(tmp_path: Path) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    plans = _plans(tmp_path, [one], _lookup({"one": _report(one.path)}))
    assert _shown(plans["one"], *LOOKUPS) == ("pass: ", "pass: ", "pass: ")


@pytest.mark.parametrize(
    ("release_id", "expected"),
    [(None, "fail: best match 50.0% is below 75%"), ("rel-1", "pass: ")],
    ids=["search", "forced"],
)
def test_a_match_below_the_threshold_fails_unless_forced(
    tmp_path: Path, release_id: str | None, expected: str
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    weak = _report(one.path, candidates=(replace(BEST, similarity=0.5),))
    plans = _plans(tmp_path, [one], _lookup({"one": weak}), release_id=release_id)
    assert _shown(plans["one"], "match")[0] == expected


@pytest.mark.parametrize(
    ("release_id", "expected"),
    [(None, "fail: best match 50.0% is below 75%"), ("rel-1", "pass: ")],
    ids=["search", "same-id"],
)
def test_only_a_run_with_the_same_id_reuses_a_forced_match(
    tmp_path: Path, release_id: str | None, expected: str
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    weak = _report(one.path, candidates=(replace(BEST, similarity=0.5),))
    _ = _plans(tmp_path, [one], _lookup({"one": weak}), release_id="rel-1")
    plans = _plans(tmp_path, [one], _lookup({"one": weak}), release_id=release_id)
    assert _shown(plans["one"], "match")[0] == expected


def test_a_match_failed_by_a_source_error_is_looked_up_again(tmp_path: Path) -> None:
    one = release(tmp_path / "one")
    down = SourceError(source="MusicBrainz", message="down")
    error = NoMatch(SourceFailed(failure=SourceFailure(problem=down)), ("MusicBrainz",))
    _ = _plans(tmp_path, [one], _lookup({"one": error}))
    plans = _plans(tmp_path, [one], _lookup({"one": NoMatch(NoCandidates())}))
    assert _shown(plans["one"], *LOOKUPS) == (
        "fail: no candidates",
        "blocked by match",
        "blocked by match",
    )


@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        ((("Discogs",), ("Discogs",)), ("fail", "fail")),
        ((("Discogs",), ("Discogs",), ()), ("fail", "fail", "not run")),
        (
            (("Discogs",), (), ("Discogs",), ("Discogs",)),
            ("fail", "pass", "fail", "fail"),
        ),
    ],
    ids=["none-remain", "stops-before-the-third", "an-answer-resets"],
)
def test_lookups_stop_after_a_source_fails_on_releases_in_a_row(
    tmp_path: Path, failed: tuple[tuple[str, ...], ...], expected: tuple[str, ...]
) -> None:
    names = [f"r{index}" for index in range(len(failed))]
    releases = [release(tmp_path / name) for name in names]
    outcomes: dict[str, MatchOutcome] = {
        name: NoMatch(NoCandidates(), sources) if sources else _report(tmp_path / name)
        for name, sources in zip(names, failed, strict=True)
    }
    errors = SourceErrors(2)
    plans = _plans(tmp_path, releases, _lookup(outcomes), errors=errors)
    shown = tuple(_shown(plans[name], "match")[0].partition(":")[0] for name in names)
    assert (shown, errors.stopped) == (
        expected,
        "Discogs" if "not run" in expected else None,
    )


@pytest.mark.parametrize(
    ("unassigned", "tracks", "expected"),
    [
        (
            (),
            (*TRACKS, Track(disc=1, number=3, title="Three")),
            "fail: missing 1 of 3: #3 Three",
        ),
        (
            (Path("bonus.flac"), Path("extra.flac")),
            TRACKS,
            "fail: 2 files match no track of the release",
        ),
        (
            (),
            SourceFailure(problem=SourceError(source="MusicBrainz", message="timeout")),
            "fail: MusicBrainz lookup failed: timeout",
        ),
    ],
    ids=["missing-track", "extra-files", "source-error"],
)
def test_completeness_needs_a_file_for_each_track_and_a_track_for_each_file(
    tmp_path: Path,
    unassigned: tuple[Path, ...],
    tracks: tuple[Track, ...] | SourceFailure,
    expected: str,
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    report = _report(one.path, unassigned=unassigned)
    lookup = _lookup({"one": report}, {"rel-1": tracks})
    plans = _plans(tmp_path, [one], lookup)
    assert _shown(plans["one"], "completeness") == (expected,)


def test_a_release_in_the_library_folder_cannot_enter_it(tmp_path: Path) -> None:
    library = FakeLibrary.of(tmp_path / "music", [])
    shelved = release(tmp_path / "music/shelved")
    lookup = _lookup({"shelved": _report(shelved.path)}, library=library)
    plans = _plans(tmp_path, [shelved], lookup)
    assert _shown(plans["shelved"], "library") == ("fail: it is in the library",)


def test_one_library_album_that_blocks_a_release_is_replaced(tmp_path: Path) -> None:
    old = album_record(7, "A", "B", LIBRARY / "A/B")
    one = release(tmp_path / "one", "01.flac", "02.flac")
    lookup = _lookup(
        {"one": _report(one.path, existing=(old,))},
        library=FakeLibrary.of(LIBRARY, [old]),
    )
    plan = _plans(tmp_path, [one], lookup)["one"]
    assert isinstance(plan, Plan)
    library = plan.states["library"]
    assert (_shown(plan, "library"), getattr(library, "replacement", None)) == (
        ("pass: ",),
        Replacement(album_id=7, folder=LIBRARY / "A/B"),
    )


def test_two_library_albums_that_block_a_release_keep_it_out(tmp_path: Path) -> None:
    first = album_record(7, "A", "B", LIBRARY / "A/B")
    second = album_record(8, "A", "B", LIBRARY / "A/B (2)")
    one = release(tmp_path / "one", "01.flac", "02.flac")
    lookup = _lookup(
        {"one": _report(one.path, existing=(first,), duplicates=(second,))},
        library=FakeLibrary.of(LIBRARY, [first, second]),
    )
    plans = _plans(tmp_path, [one], lookup)
    assert _shown(plans["one"], "library")[0].startswith(
        "fail: 2 library albums block it"
    )


def test_completeness_keeps_the_release_s_tracks_and_the_missing_ones(
    tmp_path: Path,
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    third = Track(disc=1, number=3, title="Three")
    report = _report(one.path, unassigned=(Path("bonus.flac"),))
    lookup = _lookup({"one": report}, {"rel-1": (*TRACKS, third)})
    plan = _plans(tmp_path, [one], lookup)["one"]
    assert isinstance(plan, Plan)
    assert plan.states["completeness"] == CompletenessResult(
        status=Status.FAILED,
        tracks=(*TRACKS, third),
        missing=(third,),
        unassigned=1,
    )


def test_an_album_added_after_a_cached_match_blocks_the_next_plan(
    tmp_path: Path,
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    matcher = FakeMatcher({"one": _report(one.path)})
    catalog = FakeCatalog({"rel-1": TRACKS})
    library = FakeLibrary.of(LIBRARY, [])
    first = _plans(tmp_path, [one], Lookup(library, matcher, catalog))["one"]
    added = album_record(9, "A", "B", LIBRARY / "A/B")
    later = FakeLibrary.of(LIBRARY, [added])
    second = _plans(tmp_path, [one], Lookup(later, matcher, catalog))["one"]
    assert isinstance(first, Plan)
    assert isinstance(second, Plan)
    assert (
        first.states["library"],
        second.states["library"],
        matcher.asked,
    ) == (
        LibraryResult(status=Status.PASSED, files=_placed("A/B")),
        LibraryResult(
            status=Status.PASSED,
            replacement=Replacement(album_id=9, folder=LIBRARY / "A/B"),
            files=_placed("A/B (replacing 9)"),
        ),
        [None],
    )


def test_the_next_plan_places_the_files_for_an_album_added_after_a_cached_match(
    tmp_path: Path,
) -> None:
    one = release(tmp_path / "one", "01.flac", "02.flac")
    matcher = FakeMatcher({"one": _report(one.path)})
    catalog = FakeCatalog({"rel-1": TRACKS})
    _ = _plans(tmp_path, [one], Lookup(FakeLibrary.of(LIBRARY, []), matcher, catalog))
    later = FakeLibrary.of(LIBRARY, [album_record(9, "A", "B", LIBRARY / "A/B")])
    plan = _plans(tmp_path, [one], Lookup(later, matcher, catalog))["one"]
    assert isinstance(plan, Plan)
    lines = release_lines(judge(plan, skipping=skip_none), verbose=False)
    shown = [str(line).split(maxsplit=1) for line in lines]
    imported = album_import(plan, later, Vocabulary.of((), {}, ()), Sources.of(SOURCES))
    assert (
        matcher.asked,
        [text for label, text in shown if label == "folder"],
        imported.destination,
    ) == ([None], ["A/B (replacing 9)"], Path("A/B (replacing 9)"))


def _placed(folder: str) -> tuple[PlannedFile, ...]:
    tags = PlannedTags(normalized=(), raw=(), genres=())
    planned = PlannedFile(
        source=Path("01.flac"),
        fields={},
        tags=tags,
        destination=Path(folder, "01.flac"),
    )
    return (planned,)
