from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.actions.import_.phase import SkippedImportError
from beets_manager.actions.import_.questions import Decision, NotReplacing, Skipped
from beets_manager.actions.import_.scope import RunScope
from beets_manager.core.albums.vocabulary import genre_key
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.interfaces.web.models import JobState
from beets_manager.interfaces.web.queue.reasons import Interrupted, JobError
from beets_manager.workflows.session import (
    ImportSession,
    Outcome,
    ProposingLibrary,
    admitted_albums,
    apply_decisions,
    share_scope,
    summarize,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.actions.import_.apply import AlbumListener
    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.interfaces.web.queue.entries import Choice, Entry
    from beets_manager.interfaces.web.queue.reasons import JobReason
    from beets_manager.interfaces.web.queue.session import QueueSession
    from beets_manager.workflows.context import AppContext


@dataclass(frozen=True, slots=True)
class AlbumResult:
    """How a job's import ended, why, and the genres that its album carries."""

    state: JobState
    reason: JobReason | None
    genres: tuple[str, ...]


def import_album(
    context: AppContext,
    session: QueueSession,
    entry: Entry,
    on_album: AlbumListener,
) -> AlbumResult:
    """Import a ready entry's album as chosen, then share it.

    The caller holds the mutation lock. The plan is admitted again, as an import
    from the command line admits it, so that a release that changed or vanished
    since its plan is skipped.
    """
    planned, choice = entry.planned, entry.choice
    if isinstance(planned, Unplanned) or choice is None:
        raise TypeError(entry)
    live = (session.library, session.importer)

    def justify(folder: Path, check: str, suggested: str) -> str:
        del folder
        return entry.overrides.get(check, "").strip() or suggested

    importing = ImportSession(session.sources, live, session.lookups.lookup, justify)
    outcome = Outcome()
    proposing = ProposingLibrary.of(context, session.library)
    albums = admitted_albums(context, importing, proposing, [planned], outcome)
    decisions = [_decision(album, choice) for album in albums]
    outcome.declined.extend(d for d in decisions if isinstance(d, Skipped))
    apply_decisions(context, live, [planned], decisions, outcome, on_album=on_album)
    code = summarize(context, outcome, dry_run=False)
    scope = RunScope((planned.plan.release,))
    if (report := outcome.report) is not None:
        scope = scope.imported(report.albums, report.replaced)
    _ = share_scope(context, session.library, scope, code)
    return _result(outcome, decisions)


def kept_genres(added: Sequence[str], carried: Sequence[str]) -> list[str]:
    """Return each genre of ``added`` that an imported album carries."""
    keys = {genre_key(genre) for genre in carried}
    return [genre for genre in added if genre_key(genre) in keys]


def _decision(album: AlbumImport, choice: Choice) -> Decision | Skipped:
    if album.replacement is not None and not choice.replace:
        return Skipped(album, NotReplacing(album.replacement.folder))
    return Decision(album, choice.category, choice.genres)


def _result(outcome: Outcome, decisions: Sequence[Decision | Skipped]) -> AlbumResult:
    report = outcome.report
    if report is not None and report.sources:
        genres = next(d.genres for d in decisions if isinstance(d, Decision))
        return AlbumResult(JobState.IMPORTED, None, genres)
    reasons: list[JobReason] = [
        *(refusal.reason for refusal in outcome.refused),
        *(declined.reason for declined in outcome.declined),
        *(() if report is None else (v.reason for v in report.vanished)),
    ]
    if reasons:
        return AlbumResult(JobState.SKIPPED, reasons[0], ())
    if report is not None and report.failed:
        error = report.failed[0].error
        if isinstance(error, SkippedImportError):
            return AlbumResult(JobState.SKIPPED, error.skip, ())
        return AlbumResult(JobState.ERROR, JobError(str(error)), ())
    return AlbumResult(JobState.CANCELLED, Interrupted(), ())
