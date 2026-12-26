from typing import TYPE_CHECKING

from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.core.plan.plan import judge
from beets_manager.interfaces.web.queue.batch import UndoRecord, describe, merged
from beets_manager.interfaces.web.queue.entries import searched
from beets_manager.interfaces.web.queue.plan import (
    Replan,
    choose_paths,
    plan_release,
    prepare,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets_manager.interfaces.web.queue.commands import Batch
    from beets_manager.interfaces.web.queue.entries import Choice, Entry
    from beets_manager.interfaces.web.queue.session import QueueSession
    from beets_manager.workflows.context import AppContext


class NotReplannedError(Exception):
    """A command that plans a release again, whose plan cannot run."""


NO_PLAN = "the release has no plan to match again; re-run its checks"
NOT_REPLANNED = "the release could not be planned again; re-run its checks"


def override(entry: Entry, check: str, *, enabled: bool, why: str) -> None:
    """Accept, or no longer accept, the failures of ``check`` of the entry."""
    if enabled:
        entry.overrides[check] = why
    else:
        _ = entry.overrides.pop(check, None)


def rejudge(context: AppContext, session: QueueSession, entry: Entry) -> None:
    """Judge the entry's plan again; a release that stays ready keeps its choice."""
    planned = entry.planned
    if isinstance(planned, Unplanned):
        return
    entry.planned = judge(planned.plan, skipping=entry.overrides.__contains__)
    prepare(context, session, entry, entry.choice)


def identify(
    context: AppContext, session: QueueSession, entry: Entry, release_id: str
) -> None:
    """Plan the entry again, matching it against the release that the ID names.

    The entry keeps the candidates of its last search. ``NotReplannedError`` says
    that no plan could run, and leaves the entry as it was.
    """
    planned = entry.planned
    if isinstance(planned, Unplanned):
        raise NotReplannedError(NO_PLAN)
    release = planned.plan.release
    replanned = plan_release(context, session, release, Replan(release_id), _no_wait)
    if isinstance(replanned, Unplanned):
        raise NotReplannedError(NOT_REPLANNED)
    entry.searched = searched(planned, entry.searched)
    entry.planned = judge(replanned, skipping=entry.overrides.__contains__)
    prepare(context, session, entry, None)


def choose(session: QueueSession, entry: Entry, choice: Choice) -> None:
    entry.choice = choice
    choose_paths(session, entry)


def apply_batch(
    context: AppContext,
    session: QueueSession,
    entries: Mapping[str, Entry],
    batch: Batch,
) -> UndoRecord:
    """Override, then change the choice of, each job of ``batch``.

    ``entries`` are the entries of the batch's jobs by job; the record restores
    each as it was before.
    """
    record = UndoRecord(
        describe(batch),
        {job: (dict(entry.overrides), entry.choice) for job, entry in entries.items()},
    )
    for check in batch.overrides:
        for job in check.jobs:
            entry = entries[job]
            override(entry, check.check, enabled=check.enabled, why=check.justification)
            rejudge(context, session, entry)
    for job in batch.chosen:
        entry = entries[job]
        if entry.choice is None:
            continue
        changed = merged(entry.choice, batch.change)
        if changed != entry.choice:
            choose(session, entry, changed)
    return record


def restore(
    context: AppContext,
    session: QueueSession,
    entries: Mapping[str, Entry],
    record: UndoRecord,
) -> None:
    """Undo a batch: each entry's overrides, then its choice."""
    for job, (overrides, choice) in record.before.items():
        entry = entries[job]
        if entry.overrides != overrides:
            entry.overrides = dict(overrides)
            rejudge(context, session, entry)
        if entry.album is not None and choice is not None and choice != entry.choice:
            choose(session, entry, choice)


def _no_wait() -> None:
    pass
