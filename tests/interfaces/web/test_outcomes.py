import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.import_.admission import (
    ChangedSincePlan,
    DuplicateInRun,
    SourceNotSearched,
    Unreadable,
)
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
)
from beets_manager.core.checks.flacfile import Trailer
from beets_manager.core.library.backend import (
    DuplicateInLibrary,
    EmptyGroup,
    GroupUnlisted,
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
from beets_manager.interfaces.web.models import (
    BelowThresholdView,
    ChangedSincePlanView,
    ChangedWhileCheckedView,
    CheckFailureView,
    ClosingView,
    ContentMismatchView,
    DamagedCacheView,
    DamagedFramesView,
    DeclinedIncompleteView,
    DuplicateInLibraryView,
    DuplicateInRunView,
    EmptyGroupView,
    FlacTestFailedView,
    GoneView,
    GroupUnlistedView,
    HoldsReleasesView,
    IncompleteView,
    InLibraryView,
    InsideReleaseView,
    InterruptedView,
    JobErrorView,
    LibraryAlbumView,
    LockedView,
    LowpassCutoffView,
    MalwareFoundView,
    ManyBlockingView,
    NoAudioView,
    NoCandidatesView,
    NoPlannedCandidateView,
    NoReleaseGroupsView,
    NotAcceptedView,
    NotMediaView,
    NotReplacingView,
    OutsideLibraryView,
    ReleaseNotFoundView,
    ReleaseUnreadView,
    SourceErrorView,
    SourceFailedView,
    SourceNotSearchedView,
    SplitAlbumView,
    StopperView,
    TagsAfterStreamView,
    TooDeepView,
    TracksUnavailableView,
    TrackView,
    UndecodableView,
    UnreadableFilesView,
    UnreadableView,
)
from beets_manager.interfaces.web.outcomes import detail_view, failure_view, reason_view
from beets_manager.interfaces.web.queue.reasons import (
    Closing,
    Interrupted,
    JobError,
    JobReason,
    Locked,
)

if TYPE_CHECKING:
    from pydantic import BaseModel

FAILED = Status.FAILED
# A path whose last byte is not UTF-8, which the views read as cp1252.
CAFE = Path(os.fsdecode(b"/d/caf\xe9"))
THREE = Track(disc=1, number=3, title="Three")


@pytest.mark.parametrize(
    ("detail", "view"),
    [
        (NotMedia(), NotMediaView(kind="not_media")),
        (
            ContentMismatch(description="data"),
            ContentMismatchView(kind="content_mismatch", description="data"),
        ),
        (Undecodable(), UndecodableView(kind="undecodable")),
        (DamagedFrames(count=51), DamagedFramesView(kind="damaged_frames", count=51)),
        (
            TagsAfterStream(trailers=(Trailer.ID3V1,)),
            TagsAfterStreamView(kind="tags_after_stream", trailers=["ID3v1"]),
        ),
        (FlacTestFailed(), FlacTestFailedView(kind="flac_test_failed")),
        (
            LowpassCutoff(drop_db=52.9, edge_hz=17000),
            LowpassCutoffView(kind="lowpass_cutoff", drop_db=52.9, edge_hz=17000),
        ),
        (
            MalwareFound(signature="Eicar-Signature"),
            MalwareFoundView(kind="malware_found", signature="Eicar-Signature"),
        ),
    ],
)
def test_detail_view(detail: Detail, view: BaseModel) -> None:
    assert detail_view(detail) == view


def _failed_match(problem: SourceProblem) -> MatchResult:
    failure = SourceFailed(failure=SourceFailure(problem=problem))
    return MatchResult(status=FAILED, failure=failure)


def _finding(name: str, severity: Severity = Severity.FAILURE) -> FileFinding:
    return FileFinding(
        path=Path(name), detail=DamagedFrames(count=51), severity=severity, key=""
    )


DAMAGED = DamagedFramesView(kind="damaged_frames", count=51)


@pytest.mark.parametrize(
    ("result", "view"),
    [
        (
            CheckResult(
                status=FAILED,
                findings=(
                    _finding("00.flac", Severity.WARNING),
                    _finding(os.fsdecode(b"\xe9.flac")),
                    _finding("02.flac"),
                ),
            ),
            CheckFailureView(kind="check", path="é.flac", detail=DAMAGED, others=1),
        ),
        (CheckResult(status=Status.PASSED), None),
        (
            MatchResult(status=FAILED, failure=NoCandidates()),
            NoCandidatesView(kind="no_candidates"),
        ),
        (
            MatchResult(status=FAILED, failure=UnreadableFiles(error="bad")),
            UnreadableFilesView(kind="unreadable_files", error="bad"),
        ),
        (
            _failed_match(SourceError(source="MusicBrainz", message="503")),
            SourceFailedView(
                kind="source_failed",
                failure=SourceErrorView(
                    kind="source_error", source="MusicBrainz", message="503"
                ),
            ),
        ),
        (
            _failed_match(ReleaseNotFound(source="Discogs", release_id="r1")),
            SourceFailedView(
                kind="source_failed",
                failure=ReleaseNotFoundView(
                    kind="release_not_found", source="Discogs", release_id="r1"
                ),
            ),
        ),
        (
            _failed_match(GroupUnlisted(source="Discogs", group_id="m1", error="x")),
            SourceFailedView(
                kind="source_failed",
                failure=GroupUnlistedView(
                    kind="group_unlisted", source="Discogs", group_id="m1", error="x"
                ),
            ),
        ),
        (
            _failed_match(NoReleaseGroups(source="Manual")),
            SourceFailedView(
                kind="source_failed",
                failure=NoReleaseGroupsView(kind="no_release_groups", source="Manual"),
            ),
        ),
        (
            _failed_match(
                ReleaseUnread(source="Discogs", release_id="r1", message=None)
            ),
            SourceFailedView(
                kind="source_failed",
                failure=ReleaseUnreadView(
                    kind="release_unread",
                    source="Discogs",
                    release_id="r1",
                    message=None,
                ),
            ),
        ),
        (
            MatchResult(
                status=FAILED, failure=EmptyGroup(source="MusicBrainz", group_id="g1")
            ),
            EmptyGroupView(kind="empty_group", source="MusicBrainz", group_id="g1"),
        ),
        (
            MatchResult(
                status=FAILED, failure=BelowThreshold(similarity=0.5, threshold=0.75)
            ),
            BelowThresholdView(kind="below_threshold", similarity=0.5, threshold=0.75),
        ),
        (MatchResult(status=Status.PASSED), None),
        (
            CompletenessResult(
                status=FAILED,
                tracks=(THREE, THREE, THREE, THREE),
                missing=(THREE,),
                unassigned=1,
            ),
            IncompleteView(
                kind="incomplete",
                missing=[TrackView(disc=1, number=3, title="Three")],
                tracks=4,
                unassigned=1,
            ),
        ),
        (CompletenessResult(status=Status.PASSED, tracks=(THREE,)), None),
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
            TracksUnavailableView(
                kind="tracks_unavailable",
                source="MusicBrainz",
                failure=SourceErrorView(
                    kind="source_error", source="MusicBrainz", message="timeout"
                ),
            ),
        ),
        (
            LibraryResult(status=FAILED, failure=InLibrary()),
            InLibraryView(kind="in_library"),
        ),
        (
            LibraryResult(status=FAILED, failure=ManyBlocking(albums=(CAFE, None))),
            ManyBlockingView(kind="many_blocking", albums=["/d/café", None]),
        ),
        (
            LibraryResult(
                status=FAILED,
                failure=SplitAlbum(album=CAFE, relation=Relation.EXISTING, folders=2),
            ),
            SplitAlbumView(
                kind="split_album",
                album="/d/café",
                relation=Relation.EXISTING,
                folders=2,
            ),
        ),
        (
            LibraryResult(
                status=FAILED,
                failure=OutsideLibrary(
                    album=None, relation=Relation.SAME_NAME, library=Path("/lib")
                ),
            ),
            OutsideLibraryView(
                kind="outside_library",
                album=None,
                relation=Relation.SAME_NAME,
                library="/lib",
            ),
        ),
        (LibraryResult(status=Status.PASSED), None),
        (Result(status=FAILED), None),
    ],
)
def test_failure_view(result: Result, view: BaseModel | None) -> None:
    assert failure_view(result) == view


@pytest.mark.parametrize(
    ("reason", "view"),
    [
        (TooDeep(), TooDeepView(kind="too_deep")),
        (NoAudio(), NoAudioView(kind="no_audio")),
        (HoldsReleases(), HoldsReleasesView(kind="holds_releases")),
        (
            InsideRelease(CAFE),
            InsideReleaseView(kind="inside_release", outer="/d/café"),
        ),
        (Gone(), GoneView(kind="gone")),
        (ChangedWhileChecked(), ChangedWhileCheckedView(kind="changed_while_checked")),
        (DamagedCache(CAFE), DamagedCacheView(kind="damaged_cache", file="/d/café")),
        (ChangedSincePlan(), ChangedSincePlanView(kind="changed_since_plan")),
        (Unreadable(), UnreadableView(kind="unreadable")),
        (
            SourceNotSearched("Discogs"),
            SourceNotSearchedView(kind="source_not_searched", source="Discogs"),
        ),
        (
            DuplicateInRun(CAFE),
            DuplicateInRunView(kind="duplicate_in_run", earlier="/d/café"),
        ),
        (Incomplete(), DeclinedIncompleteView(kind="declined_incomplete")),
        (NotReplacing(CAFE), NotReplacingView(kind="not_replacing", folder="/d/café")),
        (
            NoPlannedCandidate("1469", ("1470",)),
            NoPlannedCandidateView(
                kind="no_planned_candidate", release_id="1469", offered=["1470"]
            ),
        ),
        (
            DuplicateInLibrary((LibraryAlbum(2433, "LTJ Bukem & Peshay", "19.5", 0),)),
            DuplicateInLibraryView(
                kind="duplicate_in_library",
                albums=[
                    LibraryAlbumView(
                        album_id=2433,
                        artist="LTJ Bukem & Peshay",
                        album="19.5",
                        year=None,
                    )
                ],
            ),
        ),
        (Locked(), LockedView(kind="locked")),
        (Closing(), ClosingView(kind="closing")),
        (Interrupted(), InterruptedView(kind="interrupted")),
        (
            JobError(os.fsdecode(b"no such file: \xe9")),
            JobErrorView(kind="error", message="no such file: é"),
        ),
        (
            NotAccepted((Stopper("match", failed=False),)),
            NotAcceptedView(
                kind="not_accepted",
                stoppers=[
                    StopperView(
                        name="match",
                        label="Metadata match",
                        outcome="not_run",
                        failure=None,
                        blocked_by=None,
                    )
                ],
            ),
        ),
    ],
)
def test_reason_view(reason: JobReason, view: BaseModel) -> None:
    assert reason_view(reason) == view
