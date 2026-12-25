"""The text of each typed outcome, as the command line prints it."""

from typing import TYPE_CHECKING, assert_never

from beets_manager.actions.import_.admission import (
    ChangedSincePlan,
    DuplicateInRun,
    SourceNotSearched,
    Unreadable,
)
from beets_manager.actions.import_.questions import Incomplete, NotReplacing
from beets_manager.common.text import plural
from beets_manager.core.albums.proposals import (
    PERCENT,
    BelowThreshold,
    ManyBlocking,
    OutsideLibrary,
    Relation,
    SplitAlbum,
    missing_note,
)
from beets_manager.core.checks.details import detail_text
from beets_manager.core.library.backend import (
    DuplicateInLibrary,
    EmptyGroup,
    NoCandidates,
    NoPlannedCandidate,
    SourceFailed,
    UnreadableFiles,
    source_failure_text,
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

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.actions.import_.admission import Refusal
    from beets_manager.actions.import_.questions import Declined
    from beets_manager.core.library.backend import ImportSkip
    from beets_manager.core.plan.component import Loss, Result
    from beets_manager.core.plan.components.lookups import (
        LibraryFailure,
        MatchFailure,
    )
    from beets_manager.core.releases.selection import Rejection

# Why a release that a run selected is not imported, or was skipped by an answer.
type SkipReason = Refusal | Declined


def skip_text(reason: SkipReason) -> str:
    match reason:
        case TooDeep() | NoAudio() | HoldsReleases() | InsideRelease():
            return _rejection_text(reason)
        case Gone() | ChangedWhileChecked() | DamagedCache():
            return _loss_text(reason)
        case NotAccepted(stoppers=stoppers):
            return "; ".join(
                f"{stopper.component} {'failed' if stopper.failed else 'did not run'}"
                for stopper in stoppers
            )
        case ChangedSincePlan() | Unreadable() | SourceNotSearched() | DuplicateInRun():
            return _admission_text(reason)
        case Incomplete():
            return "it is incomplete"
        case NotReplacing(folder=folder):
            return f"not replacing {folder}"
        case _:
            assert_never(reason)


def failure_text(result: Result) -> str:
    """Return why a component's result failed, or "" for a result that names none."""
    match result:
        case CheckResult():
            return _check_failure(result)
        case MatchResult(failure=failure):
            return "" if failure is None else match_failure_text(failure)
        case CompletenessResult():
            return _incomplete(result)
        case LibraryResult(failure=failure):
            return "" if failure is None else _library_failure(failure)
        case _:
            return ""


def match_failure_text(failure: MatchFailure) -> str:
    match failure:
        case NoCandidates():
            return "no candidates"
        case UnreadableFiles(error=error):
            return f"error: {error}"
        case SourceFailed(failure=source_failure):
            return f"metadata source error: {source_failure_text(source_failure)}"
        case EmptyGroup(source=source, group_id=group_id):
            return f"{source} lists no releases of {group_id}"
        case BelowThreshold(similarity=similarity, threshold=threshold):
            return (
                f"best match {similarity * PERCENT:.1f}% is below"
                f" {threshold * PERCENT:.0f}%"
            )
        case _:
            assert_never(failure)


def import_skip_text(skip: ImportSkip) -> str:
    """Return why beets skipped an import."""
    match skip:
        case NoPlannedCandidate(release_id=release_id, offered=offered):
            return (
                f"no candidate has the release ID {release_id}; beets offered"
                f" {', '.join(offered) or 'none'}"
            )
        case DuplicateInLibrary(albums=albums):
            return "the library has " + "; ".join(
                f"{album.artist} - {album.album}"
                + (f" ({album.year})" if album.year else "")
                + f", album {album.album_id}"
                for album in albums
            )
        case _:
            assert_never(skip)


def _rejection_text(reason: Rejection) -> str:
    match reason:
        case TooDeep():
            return "it has audio files more than one folder below it"
        case NoAudio():
            return "it has no audio files"
        case HoldsReleases():
            return (
                "its audio files are in folders not named as discs; give it as a PATH"
                " to select each folder in it"
            )
        case InsideRelease(outer=outer):
            return f"it is inside the release {outer}"
        case _:
            assert_never(reason)


def _loss_text(reason: Loss) -> str:
    match reason:
        case Gone():
            return "it no longer exists"
        case ChangedWhileChecked():
            return "its files changed while they were checked"
        case DamagedCache(file=file):
            return (
                f"its cache file {file} cannot be read; delete it to plan the release"
                " again"
            )
        case _:
            assert_never(reason)


def _admission_text(
    reason: ChangedSincePlan | Unreadable | SourceNotSearched | DuplicateInRun,
) -> str:
    match reason:
        case ChangedSincePlan():
            return "its files changed since its plan"
        case Unreadable():
            return "its files cannot be read"
        case SourceNotSearched(source=source):
            return f"its release is from {source}, which this run does not look up"
        case DuplicateInRun(earlier=earlier):
            return f"beets would skip it as a duplicate of {earlier}"
        case _:
            assert_never(reason)


def _check_failure(result: CheckResult) -> str:
    failure = result.failure()
    if failure is None:
        return ""
    first = failure.first
    text = f"{first.path}: {detail_text(first.detail)}"
    if failure.others:
        text += f", and {plural(failure.others, 'other file')}"
    return text


def _incomplete(result: CompletenessResult) -> str:
    if (unavailable := result.failure) is not None:
        failure = source_failure_text(unavailable.failure)
        return f"{unavailable.source} lookup failed: {failure}"
    problems = [missing_note(result.tracks, result.missing)] if result.missing else []
    if unassigned := result.unassigned:
        verb = "matches" if unassigned == 1 else "match"
        problems.append(f"{plural(unassigned, 'file')} {verb} no track of the release")
    return "; ".join(problems)


def _library_failure(failure: LibraryFailure) -> str:
    cannot = "which cannot be replaced, because its"
    match failure:
        case InLibrary():
            return "it is in the library"
        case ManyBlocking(albums=albums):
            paths = ", ".join(str(album) for album in albums)
            return (
                f"{len(albums)} library albums block it, and only one can be"
                f" replaced: {paths}"
            )
        case SplitAlbum(album=album, relation=relation, folders=folders):
            blocked = _blocked_by(relation, album)
            return f"{blocked}, {cannot} files are in {plural(folders, 'folder')}"
        case OutsideLibrary(album=album, relation=relation, library=library):
            blocked = _blocked_by(relation, album)
            return f"{blocked}, {cannot} folder is not a folder inside {library}"
        case _:
            assert_never(failure)


def _blocked_by(relation: Relation, album: Path | None) -> str:
    match relation:
        case Relation.EXISTING:
            return f"the release is already in the library at {album}"
        case Relation.DUPLICATE:
            return f"beets would skip it as a duplicate of {album}"
        case Relation.SAME_NAME:
            return f"it has the album artist and album of {album}"
        case _:
            assert_never(relation)
