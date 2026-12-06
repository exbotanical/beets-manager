import signal
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.errors import UsageError
from music_manager_runtime.fs import sha256_file
from music_manager_runtime.metrics import MetricsRecorder
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.scan import FolderScanner, PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.checks.analyzers import FileSubject
from beets_manager.checks.checks import Finding, Severity
from beets_manager.checks.engine import CheckReport
from beets_manager.cli import render
from beets_manager.importing.plan import PlanStore, Proposed, Replacement
from beets_manager.importing.propose import (
    FolderProposal,
    MusicBrainzStopped,
    ProposeService,
    resolve_folders,
)
from beets_manager.importing.unmatched import UnmatchedFolder, UnmatchedStore
from beets_manager.library.backend import (
    Candidate,
    MatchReport,
    NoMatch,
    PlannedFile,
    ReleaseTrack,
)
from beets_manager.library.records import ItemRecord
from tests.fakes import FakeLibrary, album_record
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.config.model import Settings
    from beets_manager.library.backend import MatchOutcome

NO_SKIP = PathPatterns(())
MUSICBRAINZ_ERRORS = 2
ALL_PLANNED: frozenset[str] = frozenset()
TWO_TRACKS = (
    ReleaseTrack(disc=1, number=1, title="One", matched=True),
    ReleaseTrack(disc=1, number=2, title="Two", matched=True),
)


def _report(name: str, artist: str = "A") -> MatchReport:
    return MatchReport(
        candidates=(
            Candidate(
                release_id=f"rel-{name}",
                artist=artist,
                album=name,
                year=2001,
                source="MusicBrainz",
                tracks=2,
                similarity=0.95,
            ),
        ),
        tracks=TWO_TRACKS,
        unmatched_files=0,
        tag_genres=("Minimalism",),
        release_genres=(),
        existing=(),
        duplicates=(),
        duplicate_key=(artist, name),
        minimum_similarity=0.75,
    )


@dataclass
class FakeFolderChecker:
    """Reports a fixed finding for each file name that ``findings`` lists."""

    findings: Mapping[str, tuple[str, str, Severity]]
    workers: int = 1

    def scan(self, roots: Sequence[Path], skip: PathPatterns) -> list[ScannedFile]:
        return FolderScanner(NO_SKIP).scan(roots, skip)

    def check(self, files: Sequence[ScannedFile]) -> CheckReport:
        return CheckReport(
            findings=tuple(
                Finding(f.path, *self.findings[f.path.name])
                for f in files
                if f.path.name in self.findings
            ),
            subjects=tuple(
                FileSubject(f.path, sha256_file(f.path), f.stamp) for f in files
            ),
            files=len(files),
            total_bytes=sum(f.stamp.size for f in files),
            checked=len(files),
            cache_hits=0,
            cache_misses=0,
            duration_seconds=0,
            interrupted=False,
            perf=MetricsRecorder(1).summary(),
        )


@dataclass
class FakeMatcher:
    """Answers each folder, found by the name of its first file's folder, from data."""

    outcomes: Mapping[str, MatchOutcome]
    # The folders whose match previews no file.
    unplanned: frozenset[str] = ALL_PLANNED
    last: str = ""

    def match(self, files: Sequence[Path], release_id: str | None) -> MatchOutcome:
        self.last = files[0].parent.name
        outcome = self.outcomes[self.last]
        # A lookup by id finds that release only.
        if isinstance(outcome, MatchReport) and release_id not in {
            None,
            outcome.best.release_id,
        }:
            return NoMatch("no candidates")
        return outcome

    def preview(self, replacing: int | None) -> tuple[PlannedFile, ...]:
        # A replaced album would change only an %aunique suffix, which these lack.
        del replacing
        if self.last in self.unplanned:
            return ()
        return tuple(
            PlannedFile(
                source=Path(f"/downloads/{self.last}/0{n}.flac"),
                destination=Path(f"A/{self.last}/0{n} T.flac"),
            )
            for n in (1, 2)
        )


class Scenario:
    def __init__(self, root: Path) -> None:
        self.downloads: Path = root / "downloads"
        self.library_dir: Path = root / "lib"
        self.plans: PlanStore = PlanStore(root / "plans")
        self.unmatched: UnmatchedStore = UnmatchedStore(root / "unmatched")
        self.shutdown: ShutdownController = ShutdownController(lambda _: None)
        settings = isolated_settings(root)
        self.audio_extensions: frozenset[str] = settings.check.audio_extensions
        self.category_names: Mapping[str, str] = settings.vocabulary.category_names
        old = self.library_dir / "Old Artist/replacing"
        earlier = album_record(1, "A", "Earlier", self.library_dir / "A/Earlier")
        self.library: FakeLibrary = FakeLibrary.of(
            self.library_dir,
            [
                earlier.model_copy(update={"category": "noise", "genres": ("Drone",)}),
                album_record(7, "Old Artist", "replacing", old),
            ],
        )
        self.library.items[7] = ItemRecord(
            id=7,
            album_id=7,
            path=old / "01.mp3",
            title="t",
            disc=1,
            track=1,
            format="MP3",
        )

    def folder(self, name: str, *extra: str) -> Path:
        folder = self.downloads / name
        folder.mkdir(parents=True)
        for file_name in ("01.flac", "02.flac", "cover.jpg", "rip.log", *extra):
            _ = (folder / file_name).write_text(f"{name} {file_name}\n")
        return folder

    def propose(
        self,
        folders: Sequence[Path],
        outcomes: Mapping[str, MatchOutcome],
        release_id: str | None = None,
        unplanned: frozenset[str] = ALL_PLANNED,
    ) -> list[tuple[str, str | None, bool]]:
        return [
            (p.folder.name, p.reason, self.plans.path(p.folder).exists())
            for p in self.run(folders, outcomes, release_id, unplanned)
            if isinstance(p, FolderProposal)
        ]

    def run(
        self,
        folders: Sequence[Path],
        outcomes: Mapping[str, MatchOutcome],
        release_id: str | None = None,
        unplanned: frozenset[str] = ALL_PLANNED,
    ) -> list[FolderProposal | MusicBrainzStopped]:
        checker = FakeFolderChecker(
            {
                "bad.flac": (
                    "decode",
                    "ffmpeg cannot decode the file",
                    Severity.FAILURE,
                ),
                "setup.exe": ("type", "neither audio nor artwork", Severity.INFO),
            }
        )
        service = ProposeService(
            library=self.library,
            matcher=FakeMatcher(outcomes, unplanned),
            plans=self.plans,
            unmatched=self.unmatched,
            progress=ProgressState(),
            shutdown=self.shutdown,
            audio_extensions=self.audio_extensions,
            stop_after_musicbrainz_errors=MUSICBRAINZ_ERRORS,
            category_names=self.category_names,
        )
        files = checker.scan(folders, NO_SKIP)
        check = checker.check(files)
        return list(service.propose(folders, files, check, release_id))


def test_failing_checks_and_no_match_fail_but_a_type_line_does_not(
    tmp_path: Path,
) -> None:
    scenario = Scenario(tmp_path)
    folders = [
        scenario.folder("good"),
        scenario.folder("checked", "bad.flac"),
        scenario.folder("nomatch"),
        scenario.folder("typed", "setup.exe"),
    ]
    outcomes = {
        "good": _report("good"),
        "nomatch": NoMatch("no candidates"),
        "typed": _report("typed"),
    }
    assert scenario.propose(folders, outcomes) == [
        ("good", None, True),
        ("checked", "1 of its files failed the checks", False),
        ("nomatch", "no candidates", False),
        ("typed", None, True),
    ]


def test_a_failing_folder_loses_its_earlier_plan(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("one")
    _ = scenario.propose([folder], {"one": _report("one")})
    again = scenario.propose([folder], {"one": NoMatch("no candidates")})
    assert again == [("one", "no candidates", False)]


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        (
            {"one": _report("one"), "two": _report("one")},
            [
                ("one", None, True),
                (
                    "two",
                    "beets would skip it as a duplicate of {one} of this run",
                    False,
                ),
            ],
        ),
        (
            {"one": _report("one"), "two": _report("two")},
            [("one", None, True), ("two", None, True)],
        ),
    ],
)
def test_duplicates_within_one_run(
    tmp_path: Path,
    outcomes: Mapping[str, MatchOutcome],
    expected: list[tuple[str, str | None, bool]],
) -> None:
    scenario = Scenario(tmp_path)
    folders = [scenario.folder("one"), scenario.folder("two")]
    rendered = [
        (name, None if reason is None else reason.format(one=folders[0]), saved)
        for name, reason, saved in expected
    ]
    assert scenario.propose(folders, outcomes) == rendered


def test_a_match_that_previews_no_file_fails_and_loses_its_earlier_plan(
    tmp_path: Path,
) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("one")
    outcomes = {"one": _report("one")}
    _ = scenario.propose([folder], outcomes)
    again = scenario.propose([folder], outcomes, unplanned=frozenset({"one"}))
    assert again == [("one", "the release matches no file of the folder", False)]


def test_a_folder_without_audio_fails(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.downloads / "scans"
    folder.mkdir(parents=True)
    _ = (folder / "cover.jpg").write_text("jpeg\n")
    assert scenario.propose([folder], {}) == [("scans", "no audio files", False)]


@pytest.mark.parametrize(
    ("release_id", "expected"),
    [
        (None, "best match 40.0% is below 75%"),
        ("rel-one", None),
        ("rel-other", "no candidates"),
    ],
)
def test_an_id_waives_the_similarity_threshold(
    tmp_path: Path, release_id: str | None, expected: str | None
) -> None:
    scenario = Scenario(tmp_path)
    report = _report("one")
    weak = replace(report, candidates=(replace(report.best, similarity=0.4),))
    proposals = scenario.propose([scenario.folder("one")], {"one": weak}, release_id)
    assert proposals == [("one", expected, expected is None)]


def test_plan_records_the_proposal(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("partial", "setup.exe")
    missing = (
        *TWO_TRACKS,
        ReleaseTrack(disc=1, number=3, title="100% $5", matched=False),
    )
    report = replace(_report("partial"), tracks=missing, tag_genres=())
    _ = scenario.propose([folder], {"partial": report})
    plan = scenario.plans.load(folder)
    assert (
        plan.release_id,
        [entry.path.name for entry in plan.manifest],
        plan.manifest[0].sha256,
        plan.tracks,
        plan.destination,
        plan.category,
        plan.genres,
        plan.missing,
        plan.missing_note,
        plan.replacement,
    ) == (
        "rel-partial",
        ["01.flac", "02.flac", "cover.jpg", "rip.log", "setup.exe"],
        sha256_file(folder / "01.flac").hex(),
        2,
        Path("A/partial"),
        Proposed(value="noise", source="albums by A"),
        (Proposed(value="Drone", source="albums by A"),),
        1,
        "missing 1 of 3: #3 100% $5",
        None,
    )


@pytest.mark.parametrize(
    ("release_genres", "tag_genres", "expected"),
    [
        (
            ("Minimal", "DRONE"),
            ("Minimalism", "drone"),
            (
                ("Minimal", "MusicBrainz release"),
                ("Drone", "MusicBrainz release"),
                ("Minimalism", "the files' tags"),
            ),
        ),
        (
            (),
            ("Minimalism",),
            (("Drone", "albums by A"), ("Minimalism", "the files' tags")),
        ),
        ((), (), (("Drone", "albums by A"),)),
    ],
    ids=["release-first", "artist-before-tags", "artist-only"],
)
def test_genres_are_proposed_from_every_source(
    tmp_path: Path,
    release_genres: tuple[str, ...],
    tag_genres: tuple[str, ...],
    expected: tuple[tuple[str, str], ...],
) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("one")
    report = replace(
        _report("one"), release_genres=release_genres, tag_genres=tag_genres
    )
    _ = scenario.propose([folder], {"one": report})
    genres = scenario.plans.load(folder).genres
    assert tuple((genre.value, genre.source) for genre in genres) == expected


# Library albums as the archive has them after its genre alignment of 2026-12-01.
ARCHIVE = (
    ("Can", "Rock", ("Krautrock", "Experimental Rock")),
    ("DNA", "Rock", ("No Wave", "Post-Punk", "Art Rock")),
    ("Source Direct", "Electronic", ("Drum and Bass", "Jungle")),
    ("Ladytron", "Pop", ("Synth Pop", "New Wave")),
    ("R. Stevie Moore", "Pop", ("Lo-Fi", "Art Pop")),
)


def _sheet_report(
    artist: str, source: str, release: tuple[str, ...], tags: tuple[str, ...]
) -> MatchReport:
    report = _report("sheet", artist=artist)
    best = replace(report.best, source=source)
    return replace(report, candidates=(best,), release_genres=release, tag_genres=tags)


@pytest.mark.parametrize(
    ("report", "expected"),
    [
        (
            _sheet_report(
                "Neu!",
                "MusicBrainz",
                ("krautrock", "electronic", "experimental", "rock"),
                (),
            ),
            (
                ("Rock", "library albums with Krautrock"),
                (("Krautrock", "MusicBrainz release"),),
                "Rock (from library albums with Krautrock)",
            ),
        ),
        (
            _sheet_report(
                "Ladytron",
                "Discogs",
                ("Electro", "Synth-pop"),
                ("Alternative/Indie Rock", "Electronic", "Indie Electronic"),
            ),
            (
                ("Pop", "albums by Ladytron"),
                (
                    ("Electro", "Discogs release"),
                    ("Synth Pop", "Discogs release"),
                    ("New Wave", "albums by Ladytron"),
                    ("Alternative/Indie Rock", "the files' tags"),
                    ("Indie Electronic", "the files' tags"),
                ),
                "Pop (from 1 album by Ladytron)",
            ),
        ),
        (
            _sheet_report(
                "Ariel Pink",
                "MusicBrainz",
                ("electronic", "lo-fi", "pop rock", "rock", "experimental"),
                (),
            ),
            (
                ("Pop", "library albums with Lo-Fi"),
                (("Lo-Fi", "MusicBrainz release"), ("Pop Rock", "MusicBrainz release")),
                "Pop (from library albums with Lo-Fi)",
            ),
        ),
        (
            _sheet_report(
                "Boymerang",
                "MusicBrainz",
                ("drum and bass", "electronic", "footwork jungle", "techstep"),
                ("Jungle",),
            ),
            (
                ("Electronic", "library albums with Drum and Bass, Jungle"),
                (
                    ("Drum and Bass", "MusicBrainz release"),
                    ("Footwork Jungle", "MusicBrainz release"),
                    ("Techstep", "MusicBrainz release"),
                    ("Jungle", "the files' tags"),
                ),
                "Electronic (from library albums with Drum and Bass, Jungle)",
            ),
        ),
        (
            _sheet_report(
                "James Chance",
                "MusicBrainz",
                ("no wave", "dance-punk", "jazz-funk"),
                ("Art Punk",),
            ),
            (
                ("Rock", "library albums with No Wave"),
                (
                    ("No Wave", "MusicBrainz release"),
                    ("Dance-Punk", "MusicBrainz release"),
                    ("Jazz-Funk", "MusicBrainz release"),
                    ("Art Punk", "the files' tags"),
                ),
                "Rock (from library albums with No Wave)",
            ),
        ),
    ],
    ids=["neu", "ladytron", "ariel-pink", "boymerang", "james-chance"],
)
def test_the_sheet_of_2026_12_01_gets_the_approved_vocabulary(
    tmp_path: Path,
    report: MatchReport,
    expected: tuple[tuple[str, str], tuple[tuple[str, str], ...], str],
) -> None:
    scenario = Scenario(tmp_path)
    for album_id, (artist, category, genres) in enumerate(ARCHIVE, start=10):
        album = album_record(album_id, artist, "X", scenario.library_dir / artist)
        scenario.library.records[album_id] = album.model_copy(
            update={"category": category, "genres": genres}
        )
    folder = scenario.folder("sheet")
    (proposal,) = scenario.run([folder], {"sheet": report})
    assert isinstance(proposal, FolderProposal)
    plan = scenario.plans.load(folder)
    rendered = [
        str(line).removeprefix("  category  ")
        for line in render.proposal(proposal, (), files=False)
        if str(line).startswith("  category  ")
    ]
    assert (
        (plan.category.value, plan.category.source),
        tuple((genre.value, genre.source) for genre in plan.genres),
        *rendered,
    ) == expected


def test_one_blocking_old_album_becomes_the_replacement(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("replacing")
    old = scenario.library.records[7]
    report = replace(_report("replacing", artist="Old Artist"), duplicates=(old,))
    proposals = scenario.propose([folder], {"replacing": report})
    assert (proposals, scenario.plans.load(folder).replacement) == (
        [("replacing", None, True)],
        Replacement(album_id=7, folder=scenario.library_dir / "Old Artist/replacing"),
    )


def test_a_signal_stops_before_the_next_folder(tmp_path: Path) -> None:
    scenario = Scenario(tmp_path)
    folders = [scenario.folder("one"), scenario.folder("two")]
    outcomes = {"one": _report("one"), "two": _report("two")}
    scenario.shutdown.receive(signal.SIGINT)
    assert scenario.propose(folders, outcomes) == []


@pytest.mark.parametrize("names", [["b", "a"], []])
def test_resolve_folders_reads_the_downloads(
    settings: Settings, tmp_path: Path, names: list[str]
) -> None:
    downloads = tmp_path / "downloads"
    for name in [*names, "incomplete"]:
        (downloads / name).mkdir(parents=True)
    _ = (downloads / "loose.flac").write_text("x")
    paths = settings.paths.model_copy(
        update={"downloads": downloads, "ignore": (str(downloads / "incomplete"),)}
    )
    assert resolve_folders([], paths) == [downloads / name for name in sorted(names)]


@pytest.mark.parametrize("paths", [[], [Path("absent")]])
def test_resolve_folders_refuses(
    settings: Settings, tmp_path: Path, paths: list[Path]
) -> None:
    with pytest.raises(UsageError):
        _ = resolve_folders([tmp_path / path for path in paths], settings.paths)


def test_resolve_folders_makes_paths_absolute_once(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "a").mkdir()
    monkeypatch.chdir(tmp_path)
    paths = [Path("a"), Path("./a/")]
    assert resolve_folders(paths, settings.paths) == [tmp_path / "a"]


MUSICBRAINZ_DOWN = ("MusicBrainz",)


def _musicbrainz_down(name: str) -> MatchReport:
    return replace(_report(name), failed_sources=MUSICBRAINZ_DOWN)


@pytest.mark.parametrize(
    ("outcomes", "expected"),
    [
        (
            {
                "a": _musicbrainz_down("a"),
                "b": NoMatch("no candidates", MUSICBRAINZ_DOWN),
                "c": _report("c"),
                "d": _report("d"),
            },
            ["a", "b", (2, ("c", "d"))],
        ),
        (
            {
                "a": _musicbrainz_down("a"),
                "b": _report("b"),
                "c": _musicbrainz_down("c"),
                "d": _report("d"),
            },
            ["a", "b", "c", "d"],
        ),
        (
            {
                "a": _musicbrainz_down("a"),
                "b": replace(_report("b"), failed_sources=("Discogs",)),
                "c": _musicbrainz_down("c"),
                "d": _musicbrainz_down("d"),
            },
            ["a", "b", "c", "d"],
        ),
        (
            {
                "a": _report("a"),
                "b": _report("b"),
                "c": _musicbrainz_down("c"),
                "d": _musicbrainz_down("d"),
            },
            ["a", "b", "c", "d"],
        ),
    ],
    ids=["two-in-a-row", "reset-by-an-answer", "other-source", "at-the-end"],
)
def test_the_run_stops_after_musicbrainz_errors_in_a_row(
    tmp_path: Path,
    outcomes: Mapping[str, MatchOutcome],
    expected: list[str | tuple[int, tuple[str, ...]]],
) -> None:
    scenario = Scenario(tmp_path)
    folders = [scenario.folder(name) for name in outcomes]
    observed = [
        outcome.folder.name
        if isinstance(outcome, FolderProposal)
        else (outcome.errors, tuple(folder.name for folder in outcome.remaining))
        for outcome in scenario.run(folders, outcomes)
    ]
    assert observed == expected


def test_a_folder_without_a_lookup_keeps_the_count_and_a_stop_keeps_later_plans(
    tmp_path: Path,
) -> None:
    scenario = Scenario(tmp_path)
    folders = [
        scenario.folder("a"),
        scenario.folder("b", "bad.flac"),
        scenario.folder("c"),
        scenario.folder("d"),
    ]
    _ = scenario.propose([folders[3]], {"d": _report("d")})
    outcomes = {"a": _musicbrainz_down("a"), "c": _musicbrainz_down("c")}
    last = scenario.run(folders, outcomes)[-1]
    assert (last, scenario.plans.path(folders[3]).exists()) == (
        MusicBrainzStopped(errors=2, remaining=(folders[3],)),
        True,
    )


EARLIER = "the reason of an earlier run"


def _weak() -> MatchReport:
    report = _report("one")
    return replace(report, candidates=(replace(report.best, similarity=0.5),))


def _record(folder: Path) -> UnmatchedFolder:
    recorded = datetime(2026, 12, 1, tzinfo=UTC)
    return UnmatchedFolder(folder=folder, reason=EARLIER, best=None, recorded=recorded)


# Two library albums block the folder, and only one can be replaced.
BLOCKED = replace(
    _report("one"),
    existing=(
        album_record(1, "A", "One", Path("/lib/A/One")),
        album_record(2, "A", "One (2)", Path("/lib/A/One (2)")),
    ),
)


@pytest.mark.parametrize(
    ("outcome", "extra", "expected"),
    [
        (NoMatch("no candidates"), (), ("no candidates", None)),
        (_weak(), (), ("best match 50.0% is below 75%", "rel-one")),
        (
            replace(_report("one"), unmatched_files=2),
            (),
            ("2 files match no track of the release", "rel-one"),
        ),
        (NoMatch("no candidates", MUSICBRAINZ_DOWN), (), (EARLIER, None)),
        (replace(_weak(), failed_sources=("Discogs",)), (), (EARLIER, None)),
        (_report("one"), (), None),
        (_report("one"), ("bad.flac",), None),
        (NoMatch("error: unreadable"), (), None),
        (BLOCKED, (), None),
    ],
    ids=[
        "no-candidates",
        "below-threshold",
        "files-match-no-track",
        "no-candidates-after-a-source-error",
        "below-threshold-after-a-source-error",
        "passes",
        "fails-the-checks",
        "unreadable",
        "unreplaceable",
    ],
)
def test_only_a_folder_whose_match_alone_fails_is_recorded(
    tmp_path: Path,
    outcome: MatchOutcome,
    extra: tuple[str, ...],
    expected: tuple[str, str | None] | None,
) -> None:
    scenario = Scenario(tmp_path)
    folder = scenario.folder("one", *extra)
    scenario.unmatched.save(_record(folder))
    _ = scenario.run([folder], {"one": outcome})
    found = None
    if scenario.unmatched.path(folder).exists():
        record = scenario.unmatched.load(folder)
        best = None if record.best is None else record.best.release_id
        found = (record.reason, best)
    assert found == expected


def test_a_stop_after_musicbrainz_errors_keeps_the_records_of_later_folders(
    tmp_path: Path,
) -> None:
    scenario = Scenario(tmp_path)
    folders = [scenario.folder(name) for name in ("a", "b", "c")]
    scenario.unmatched.save(_record(folders[2]))
    outcomes = {"a": _musicbrainz_down("a"), "b": _musicbrainz_down("b")}
    _ = scenario.run(folders, outcomes)
    assert scenario.unmatched.folders() == [folders[2]]
