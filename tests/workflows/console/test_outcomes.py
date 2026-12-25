from pathlib import Path

import pytest

from beets_manager.actions.import_.admission import (
    ChangedSincePlan,
    DuplicateInRun,
    SourceNotSearched,
    Unreadable,
)
from beets_manager.actions.import_.apply import FailedAlbum
from beets_manager.actions.import_.phase import SkippedImportError
from beets_manager.actions.import_.questions import Incomplete, NotReplacing
from beets_manager.core.albums.proposals import (
    BelowThreshold,
    ManyBlocking,
    OutsideLibrary,
    Relation,
    SplitAlbum,
)
from beets_manager.core.checks.checks import Severity
from beets_manager.core.checks.details import (
    ContentMismatch,
    DamagedFrames,
    Detail,
    FlacTestFailed,
    LowpassCutoff,
    MalwareFound,
    NotMedia,
    TagsAfterStream,
    Undecodable,
    detail_text,
)
from beets_manager.core.checks.flacfile import Trailer
from beets_manager.core.library.backend import (
    DuplicateInLibrary,
    EmptyGroup,
    GroupUnlisted,
    ImportSkip,
    LibraryAlbum,
    NoCandidates,
    NoPlannedCandidate,
    NoReleaseGroups,
    ReleaseNotFound,
    ReleaseUnread,
    SourceError,
    SourceFailed,
    SourceFailure,
    SourceProblem,
    Track,
    UnreadableFiles,
    source_failure_text,
)
from beets_manager.core.plan.component import (
    ChangedWhileChecked,
    DamagedCache,
    Gone,
    Result,
    Status,
)
from beets_manager.core.plan.components.checks import CheckResult, FileFinding
from beets_manager.core.plan.components.lookups import (
    CompletenessResult,
    InLibrary,
    LibraryResult,
    MatchFailure,
    MatchResult,
    TracksUnavailable,
)
from beets_manager.core.plan.plan import NotAccepted, Stopper
from beets_manager.core.releases.selection import (
    HoldsReleases,
    InsideRelease,
    NoAudio,
    TooDeep,
)
from beets_manager.workflows.console import render
from beets_manager.workflows.console.outcomes import (
    SkipReason,
    failure_text,
    import_skip_text,
    match_failure_text,
    skip_text,
)

FAILED = Status.FAILED
OLD = Path("/lib/Old Artist/replacing")
CANNOT = ", which cannot be replaced, because its"
TRACKS = (Track(disc=1, number=1, title="One"), Track(disc=1, number=2, title="Two"))


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        (TooDeep(), "it has audio files more than one folder below it"),
        (NoAudio(), "it has no audio files"),
        (
            HoldsReleases(),
            (
                "its audio files are in folders not named as discs; give it as a PATH"
                " to select each folder in it"
            ),
        ),
        (InsideRelease(Path("/d/discs")), "it is inside the release /d/discs"),
        (Gone(), "it no longer exists"),
        (ChangedWhileChecked(), "its files changed while they were checked"),
        (
            DamagedCache(Path("/c/one.json")),
            (
                "its cache file /c/one.json cannot be read; delete it to plan the"
                " release again"
            ),
        ),
        (
            NotAccepted(
                (Stopper("decode", failed=True), Stopper("match", failed=False))
            ),
            "decode failed; match did not run",
        ),
        (ChangedSincePlan(), "its files changed since its plan"),
        (Unreadable(), "its files cannot be read"),
        (
            SourceNotSearched("Discogs"),
            "its release is from Discogs, which this run does not look up",
        ),
        (
            DuplicateInRun(Path("/d/one")),
            "beets would skip it as a duplicate of /d/one",
        ),
        (Incomplete(), "it is incomplete"),
        (NotReplacing(OLD), f"not replacing {OLD}"),
    ],
)
def test_skip_text(reason: SkipReason, expected: str) -> None:
    assert skip_text(reason) == expected


@pytest.mark.parametrize(
    ("detail", "expected"),
    [
        (NotMedia(), "neither audio nor artwork"),
        (ContentMismatch(description="data"), "data"),
        (Undecodable(), "ffmpeg cannot decode the file"),
        (DamagedFrames(count=1), "1 damaged frame"),
        (DamagedFrames(count=51), "51 damaged frames"),
        (
            TagsAfterStream(trailers=(Trailer.ID3V1,)),
            "flac -t skips the tags after the FLAC stream: ID3v1",
        ),
        (FlacTestFailed(), "flac -t reports an error"),
        (LowpassCutoff(drop_db=52.9, edge_hz=17000), "52 dB drop at 17 kHz"),
        (MalwareFound(signature="Eicar-Signature"), "Eicar-Signature"),
    ],
)
def test_detail_text(detail: Detail, expected: str) -> None:
    assert detail_text(detail) == expected


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (
            SourceError(source="MusicBrainz", message="Error in x: 503"),
            "Error in x: 503",
        ),
        (
            ReleaseNotFound(source="Discogs", release_id="r1"),
            "Discogs has no release r1",
        ),
        (
            GroupUnlisted(source="Discogs", group_id="m1", error="timed out"),
            "Discogs lists no releases of m1: timed out",
        ),
        (
            GroupUnlisted(source="Discogs", group_id="m1"),
            "Discogs lists no releases of m1",
        ),
        (NoReleaseGroups(source="Manual"), "Manual has no release groups"),
        (
            ReleaseUnread(source="Discogs", release_id="r1", message=None),
            "Discogs release r1: it is not found",
        ),
        (
            ReleaseUnread(source="Discogs", release_id="r1", message="Error in x"),
            "Discogs release r1: Error in x",
        ),
    ],
)
def test_source_failure_text(problem: SourceProblem, expected: str) -> None:
    assert source_failure_text(SourceFailure(problem=problem)) == expected


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (NoCandidates(), "no candidates"),
        (UnreadableFiles(error="cannot read 01.flac"), "error: cannot read 01.flac"),
        (
            SourceFailed(
                failure=SourceFailure(
                    problem=SourceError(source="MusicBrainz", message="Error in x")
                )
            ),
            "metadata source error: Error in x",
        ),
        (
            EmptyGroup(source="MusicBrainz", group_id="g1"),
            "MusicBrainz lists no releases of g1",
        ),
        (
            BelowThreshold(similarity=0.5, threshold=0.75),
            "best match 50.0% is below 75%",
        ),
    ],
)
def test_match_failure_text(failure: MatchFailure, expected: str) -> None:
    assert match_failure_text(failure) == expected


def _finding(name: str, severity: Severity = Severity.FAILURE) -> FileFinding:
    return FileFinding(
        path=Path(name), detail=DamagedFrames(count=51), severity=severity, key=""
    )


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (
            CheckResult(status=FAILED, findings=(_finding("01.flac"),)),
            "01.flac: 51 damaged frames",
        ),
        (
            CheckResult(
                status=FAILED,
                findings=(
                    _finding("00.flac", Severity.WARNING),
                    _finding("01.flac"),
                    _finding("01.flac"),
                    _finding("02.flac"),
                    _finding("03.flac"),
                ),
            ),
            "01.flac: 51 damaged frames, and 2 other files",
        ),
        (
            MatchResult(status=FAILED, failure=NoCandidates()),
            "no candidates",
        ),
        (
            CompletenessResult(
                status=FAILED,
                tracks=(*TRACKS, Track(disc=1, number=3, title="Three")),
                missing=(Track(disc=1, number=3, title="Three"),),
                unassigned=1,
            ),
            "missing 1 of 3: #3 Three; 1 file matches no track of the release",
        ),
        (
            CompletenessResult(status=FAILED, tracks=TRACKS, unassigned=2),
            "2 files match no track of the release",
        ),
        (
            CompletenessResult(
                status=FAILED,
                failure=TracksUnavailable(
                    source="MusicBrainz",
                    failure=SourceFailure(
                        problem=SourceError(source="MusicBrainz", message="timeout")
                    ),
                ),
            ),
            "MusicBrainz lookup failed: timeout",
        ),
        (LibraryResult(status=FAILED, failure=InLibrary()), "it is in the library"),
        (
            LibraryResult(
                status=FAILED,
                failure=ManyBlocking(albums=(OLD, Path("/lib/X/Y"))),
            ),
            f"2 library albums block it, and only one can be replaced: {OLD}, /lib/X/Y",
        ),
        (
            LibraryResult(
                status=FAILED,
                failure=SplitAlbum(album=OLD, relation=Relation.EXISTING, folders=2),
            ),
            (
                f"the release is already in the library at {OLD}{CANNOT} files are in"
                " 2 folders"
            ),
        ),
        (
            LibraryResult(
                status=FAILED,
                failure=SplitAlbum(album=OLD, relation=Relation.DUPLICATE, folders=1),
            ),
            (
                f"beets would skip it as a duplicate of {OLD}{CANNOT} files are in"
                " 1 folder"
            ),
        ),
        (
            LibraryResult(
                status=FAILED,
                failure=OutsideLibrary(
                    album=OLD, relation=Relation.SAME_NAME, library=Path("/lib")
                ),
            ),
            (
                f"it has the album artist and album of {OLD}{CANNOT} folder is not a"
                " folder inside /lib"
            ),
        ),
        (Result(status=FAILED), ""),
    ],
    ids=[
        "one-file",
        "other-files",
        "match",
        "missing-and-stray",
        "stray",
        "tracks-unavailable",
        "in-library",
        "many-blocking",
        "split-existing",
        "split-duplicate",
        "outside-same-name",
        "no-facts",
    ],
)
def test_failure_text(result: Result, expected: str) -> None:
    assert failure_text(result) == expected


@pytest.mark.parametrize(
    ("skip", "expected"),
    [
        (
            DuplicateInLibrary(
                (LibraryAlbum(2433, "LTJ Bukem & Peshay", "19.5", 1994),)
            ),
            "the library has LTJ Bukem & Peshay - 19.5 (1994), album 2433",
        ),
        (
            DuplicateInLibrary(
                (LibraryAlbum(1, "A", "B", 0), LibraryAlbum(2, "A", "B", 2001))
            ),
            "the library has A - B, album 1; A - B (2001), album 2",
        ),
        (
            NoPlannedCandidate("1469", ("1470", "1471")),
            "no candidate has the release ID 1469; beets offered 1470, 1471",
        ),
        (
            NoPlannedCandidate("1469", ()),
            "no candidate has the release ID 1469; beets offered none",
        ),
    ],
)
def test_import_skip_text(skip: ImportSkip, expected: str) -> None:
    assert import_skip_text(skip) == expected


def test_a_skipped_import_names_why_beets_skipped_it() -> None:
    skip = DuplicateInLibrary((LibraryAlbum(2433, "LTJ Bukem & Peshay", "19.5", 1994),))
    failed = FailedAlbum(Path("/d/one"), SkippedImportError(Path("/d/one"), skip))
    assert render.failed_album(failed) == (
        "  /d/one: failed: beets skipped it: the library has"
        " LTJ Bukem & Peshay - 19.5 (1994), album 2433"
    )
