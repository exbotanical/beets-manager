from typing import TYPE_CHECKING

from beets_manager.actions.import_.admission import album_import, unchanged
from beets_manager.actions.import_.apply import album_changes
from beets_manager.actions.import_.questions import Decision
from beets_manager.actions.import_.replacement import replaced_target
from beets_manager.actions.import_.strip import strippable
from beets_manager.core.plan.components.lookups import MATCH
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.core.plan.plan import judge, skip_none
from beets_manager.interfaces.web.queue.entries import Choice
from beets_manager.workflows.console import render
from beets_manager.workflows.library import folder_rules, replaced_directory
from beets_manager.workflows.plan import (
    check_components,
    component_runner,
    emit_release,
    lookup_components,
    release_scanner,
    source_errors,
)
from beets_manager.workflows.session import ProposingLibrary

if TYPE_CHECKING:
    from collections.abc import Callable

    from beets_manager.core.plan.plan import Plan, Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.interfaces.web.queue.entries import Entry
    from beets_manager.interfaces.web.queue.session import QueueSession
    from beets_manager.workflows.context import AppContext

UNREADABLE = "its files cannot be read"


def plan_release(
    context: AppContext,
    session: QueueSession,
    release: Release,
    release_id: str | None,
    waiting: Callable[[], None],
) -> Plan | Unplanned:
    """Run the components of ``release``; the lookups hold the lookup lane.

    ``release_id`` matches the release against that release alone; ``waiting``
    hears each wait for the lane.
    """
    lookups = lookup_components(
        context, session.lookups.lookup, source_errors(context), release_id
    )
    components = [
        *check_components(context),
        *session.lookups.serialized(lookups, waiting),
    ]
    rerun = (MATCH,) if release_id is not None else ()
    return next(iter(component_runner(context, components).run([release], rerun)))


def judged(context: AppContext, planned: Plan | Unplanned) -> Verdict | Unplanned:
    """Return the verdict of a new plan, accepting no failure, and print it."""
    if isinstance(planned, Unplanned):
        context.warn(render.skipped_release(planned.path, planned.reason))
        return planned
    verdict = judge(planned, skipping=skip_none)
    emit_release(context, verdict)
    return verdict


def prepare(
    context: AppContext, session: QueueSession, entry: Entry, kept: Choice | None
) -> None:
    """Set the album of an accepted entry; its choice is ``kept``, or the proposals.

    ``kept`` is the choice of a release that was ready before it was judged again.
    """
    entry.album, entry.changes, entry.choice = None, None, None
    entry.stripped, entry.chosen = {}, ()
    planned = entry.planned
    if isinstance(planned, Unplanned) or not planned.accepted:
        return
    library = session.library
    proposing = ProposingLibrary.of(context, library)
    try:
        album = album_import(
            planned.plan, library, proposing.vocabulary, session.sources
        )
        stripped = {f.source: strippable(f.source) for f in album.files}
    except OSError:
        reason = unchanged(release_scanner(context), planned.plan.release)
        entry.refused = reason or UNREADABLE
        return
    genres = tuple(genre.value for genre in album.genres)
    replacement = album.replacement
    target = (
        None
        if replacement is None
        else replaced_target(
            replacement.folder, library.directory, replaced_directory(context)
        )
    )
    decision = Decision(album, album.category.value, genres)
    entry.refused = ""
    entry.album = album
    entry.changes = album_changes(decision, album.files, target, folder_rules(context))
    entry.stripped = stripped
    entry.choice = (
        Choice(album.category.value, genres, replace=False) if kept is None else kept
    )
    choose_paths(session, entry)


def choose_paths(session: QueueSession, entry: Entry) -> None:
    """Have beets compute where each file goes for the entry's choice."""
    album, choice = entry.album, entry.choice
    if album is None or choice is None:
        entry.chosen = ()
        return
    replacement = album.replacement
    fields = Decision(album, choice.category, choice.genres).fields()
    with session.lookups.held() as lookup:
        entry.chosen = lookup.matcher.chosen(
            album.files, fields, None if replacement is None else replacement.album_id
        )
