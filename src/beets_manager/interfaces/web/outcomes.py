"""The views of the typed outcomes, which the web app formats."""

from types import MappingProxyType
from typing import TYPE_CHECKING, assert_never

from beets_manager.actions.import_.admission import (
    ChangedSincePlan,
    DuplicateInRun,
    SourceNotSearched,
    Unreadable,
)
from beets_manager.actions.import_.questions import Incomplete, NotReplacing
from beets_manager.common.text import label
from beets_manager.core.albums.proposals import (
    BelowThreshold,
    ManyBlocking,
    OutsideLibrary,
    SplitAlbum,
)
from beets_manager.core.checks.details import (
    ContentMismatch,
    DamagedFrames,
    FlacTestFailed,
    LowpassCutoff,
    MalwareFound,
    NotMedia,
    TagsAfterStream,
    Undecodable,
)
from beets_manager.core.library.backend import (
    DuplicateInLibrary,
    EmptyGroup,
    GroupUnlisted,
    NoCandidates,
    NoPlannedCandidate,
    NoReleaseGroups,
    ReleaseNotFound,
    ReleaseUnread,
    SourceError,
    SourceFailed,
    UnreadableFiles,
)
from beets_manager.core.plan.component import ChangedWhileChecked, DamagedCache, Gone
from beets_manager.core.plan.components.checks import CheckResult
from beets_manager.core.plan.components.lookups import (
    CompletenessResult,
    InLibrary,
    LibraryResult,
    MatchResult,
)
from beets_manager.core.plan.plan import NotAccepted
from beets_manager.core.releases.selection import (
    HoldsReleases,
    InsideRelease,
    NoAudio,
    TooDeep,
)
from beets_manager.interfaces.web.labels import text_label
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
from beets_manager.interfaces.web.queue.reasons import (
    Closing,
    Interrupted,
    JobError,
    Locked,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from beets_manager.core.checks.details import Detail
    from beets_manager.core.library.backend import SourceFailure
    from beets_manager.core.plan.component import Loss, Result
    from beets_manager.core.plan.components.lookups import (
        LibraryFailure,
        MatchFailure,
    )
    from beets_manager.core.releases.selection import Rejection
    from beets_manager.interfaces.web.models import (
        DetailView,
        FailureView,
        ReasonView,
        SourceFailureView,
    )
    from beets_manager.interfaces.web.queue.reasons import JobReason

# The label of each component, worded from the Plans table of README.md.
COMPONENT_LABELS: Mapping[str, str] = MappingProxyType(
    {
        "malware": "Malware scan",
        "content": "File content",
        "decode": "Audio decoding",
        "flac": "FLAC stream test",
        "transcode": "Lossy transcode",
        "type": "Other file types",
        "match": "Metadata match",
        "completeness": "Track completeness",
        "library": "Library conflict",
    }
)


def component_label(name: str) -> str:
    return COMPONENT_LABELS.get(name, name)


def detail_view(detail: Detail) -> DetailView:
    match detail:
        case NotMedia() | Undecodable() | FlacTestFailed():
            return _fixed_detail(detail)
        case ContentMismatch(description=description):
            return ContentMismatchView(
                kind="content_mismatch", description=text_label(description)
            )
        case MalwareFound(signature=signature):
            return MalwareFoundView(
                kind="malware_found", signature=text_label(signature)
            )
        case DamagedFrames() | TagsAfterStream() | LowpassCutoff():
            return _measured_detail(detail)
        case _:
            assert_never(detail)


def failure_view(result: Result) -> FailureView | None:
    """Return why a component's result failed, or None for a result that names none."""
    match result:
        case CheckResult():
            return _check_failure(result)
        case MatchResult(failure=failure):
            return None if failure is None else _match_failure(failure)
        case CompletenessResult():
            return _incomplete(result)
        case LibraryResult(failure=failure):
            return None if failure is None else _library_failure(failure)
        case _:
            return None


def reason_view(reason: JobReason) -> ReasonView:
    match reason:
        case TooDeep() | NoAudio() | HoldsReleases() | InsideRelease():
            return _rejection(reason)
        case Gone() | ChangedWhileChecked() | DamagedCache():
            return loss_view(reason)
        case ChangedSincePlan() | Unreadable() | SourceNotSearched() | DuplicateInRun():
            return _admission(reason)
        case (
            Incomplete() | NotReplacing() | NoPlannedCandidate() | DuplicateInLibrary()
        ):
            return _skipped(reason)
        case Locked() | Closing() | Interrupted() | JobError():
            return _job(reason)
        case NotAccepted(stoppers=stoppers):
            return NotAcceptedView(
                kind="not_accepted",
                stoppers=[
                    StopperView(
                        name=stopper.component,
                        label=component_label(stopper.component),
                        outcome="fail" if stopper.failed else "not_run",
                        failure=None,
                        blocked_by=None,
                    )
                    for stopper in stoppers
                ],
            )
        case _:
            assert_never(reason)


def loss_view(reason: Loss) -> ReasonView:
    match reason:
        case Gone():
            return GoneView(kind="gone")
        case ChangedWhileChecked():
            return ChangedWhileCheckedView(kind="changed_while_checked")
        case DamagedCache(file=file):
            return DamagedCacheView(kind="damaged_cache", file=label(file))
        case _:
            assert_never(reason)


def _fixed_detail(detail: NotMedia | Undecodable | FlacTestFailed) -> DetailView:
    match detail:
        case NotMedia():
            return NotMediaView(kind="not_media")
        case Undecodable():
            return UndecodableView(kind="undecodable")
        case FlacTestFailed():
            return FlacTestFailedView(kind="flac_test_failed")
        case _:
            assert_never(detail)


def _measured_detail(
    detail: DamagedFrames | TagsAfterStream | LowpassCutoff,
) -> DetailView:
    match detail:
        case DamagedFrames(count=count):
            return DamagedFramesView(kind="damaged_frames", count=count)
        case TagsAfterStream(trailers=trailers):
            return TagsAfterStreamView(
                kind="tags_after_stream", trailers=[str(t) for t in trailers]
            )
        case LowpassCutoff(drop_db=drop_db, edge_hz=edge_hz):
            return LowpassCutoffView(
                kind="lowpass_cutoff", drop_db=drop_db, edge_hz=edge_hz
            )
        case _:
            assert_never(detail)


def _source_failure(failure: SourceFailure) -> SourceFailureView:
    problem = failure.problem
    match problem:
        case SourceError(source=source, message=message):
            return SourceErrorView(
                kind="source_error", source=source, message=text_label(message)
            )
        case ReleaseNotFound(source=source, release_id=release_id):
            return ReleaseNotFoundView(
                kind="release_not_found", source=source, release_id=release_id
            )
        case GroupUnlisted(source=source, group_id=group_id, error=error):
            return GroupUnlistedView(
                kind="group_unlisted",
                source=source,
                group_id=group_id,
                error=None if error is None else text_label(error),
            )
        case NoReleaseGroups(source=source):
            return NoReleaseGroupsView(kind="no_release_groups", source=source)
        case ReleaseUnread(source=source, release_id=release_id, message=message):
            return ReleaseUnreadView(
                kind="release_unread",
                source=source,
                release_id=release_id,
                message=None if message is None else text_label(message),
            )
        case _:
            assert_never(problem)


def _check_failure(result: CheckResult) -> FailureView | None:
    failure = result.failure()
    if failure is None:
        return None
    first = failure.first
    return CheckFailureView(
        kind="check",
        path=label(first.path),
        detail=detail_view(first.detail),
        others=failure.others,
    )


def _match_failure(failure: MatchFailure) -> FailureView:
    match failure:
        case NoCandidates():
            return NoCandidatesView(kind="no_candidates")
        case UnreadableFiles(error=error):
            return UnreadableFilesView(kind="unreadable_files", error=text_label(error))
        case SourceFailed(failure=source_failure):
            return SourceFailedView(
                kind="source_failed", failure=_source_failure(source_failure)
            )
        case EmptyGroup(source=source, group_id=group_id):
            return EmptyGroupView(kind="empty_group", source=source, group_id=group_id)
        case BelowThreshold(similarity=similarity, threshold=threshold):
            return BelowThresholdView(
                kind="below_threshold", similarity=similarity, threshold=threshold
            )
        case _:
            assert_never(failure)


def _incomplete(result: CompletenessResult) -> FailureView | None:
    if (unavailable := result.failure) is not None:
        return TracksUnavailableView(
            kind="tracks_unavailable",
            source=unavailable.source,
            failure=_source_failure(unavailable.failure),
        )
    if not result.missing and not result.unassigned:
        return None
    return IncompleteView(
        kind="incomplete",
        missing=[
            TrackView(disc=t.disc, number=t.number, title=text_label(t.title))
            for t in result.missing
        ],
        tracks=len(result.tracks),
        unassigned=result.unassigned,
    )


def _library_failure(failure: LibraryFailure) -> FailureView:
    match failure:
        case InLibrary():
            return InLibraryView(kind="in_library")
        case ManyBlocking(albums=albums):
            return ManyBlockingView(
                kind="many_blocking", albums=[_path(album) for album in albums]
            )
        case SplitAlbum(album=album, relation=relation, folders=folders):
            return SplitAlbumView(
                kind="split_album",
                album=_path(album),
                relation=relation,
                folders=folders,
            )
        case OutsideLibrary(album=album, relation=relation, library=library):
            return OutsideLibraryView(
                kind="outside_library",
                album=_path(album),
                relation=relation,
                library=label(library),
            )
        case _:
            assert_never(failure)


def _rejection(reason: Rejection) -> ReasonView:
    match reason:
        case TooDeep():
            return TooDeepView(kind="too_deep")
        case NoAudio():
            return NoAudioView(kind="no_audio")
        case HoldsReleases():
            return HoldsReleasesView(kind="holds_releases")
        case InsideRelease(outer=outer):
            return InsideReleaseView(kind="inside_release", outer=label(outer))
        case _:
            assert_never(reason)


def _admission(
    reason: ChangedSincePlan | Unreadable | SourceNotSearched | DuplicateInRun,
) -> ReasonView:
    match reason:
        case ChangedSincePlan():
            return ChangedSincePlanView(kind="changed_since_plan")
        case Unreadable():
            return UnreadableView(kind="unreadable")
        case SourceNotSearched(source=source):
            return SourceNotSearchedView(kind="source_not_searched", source=source)
        case DuplicateInRun(earlier=earlier):
            return DuplicateInRunView(kind="duplicate_in_run", earlier=label(earlier))
        case _:
            assert_never(reason)


def _skipped(
    reason: Incomplete | NotReplacing | NoPlannedCandidate | DuplicateInLibrary,
) -> ReasonView:
    match reason:
        case Incomplete():
            return DeclinedIncompleteView(kind="declined_incomplete")
        case NotReplacing(folder=folder):
            return NotReplacingView(kind="not_replacing", folder=label(folder))
        case NoPlannedCandidate(release_id=release_id, offered=offered):
            return NoPlannedCandidateView(
                kind="no_planned_candidate",
                release_id=release_id,
                offered=list(offered),
            )
        case DuplicateInLibrary(albums=albums):
            return DuplicateInLibraryView(
                kind="duplicate_in_library",
                albums=[
                    LibraryAlbumView(
                        album_id=album.album_id,
                        artist=text_label(album.artist),
                        album=text_label(album.album),
                        year=album.year or None,
                    )
                    for album in albums
                ],
            )
        case _:
            assert_never(reason)


def _job(reason: Locked | Closing | Interrupted | JobError) -> ReasonView:
    match reason:
        case Locked():
            return LockedView(kind="locked")
        case Closing():
            return ClosingView(kind="closing")
        case Interrupted():
            return InterruptedView(kind="interrupted")
        case JobError(message=message):
            return JobErrorView(kind="error", message=text_label(message))
        case _:
            assert_never(reason)


def _path(path: Path | None) -> str | None:
    return None if path is None else label(path)
