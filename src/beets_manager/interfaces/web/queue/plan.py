from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.actions.import_.admission import (
    Unreadable,
    album_import,
    unchanged,
)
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


@dataclass(frozen=True, slots=True)
class Replan:
    """What a plan does apart from reading the cache.

    ``release_id`` matches the release against that release alone. The components
    that ``rerun`` names, every one when it is empty, and each that depends on them
    run again, whatever is cached.
    """

    release_id: str | None = None
    rerun: frozenset[str] | None = None


def plan_release(
    context: AppContext,
    session: QueueSession,
    release: Release,
    replan: Replan,
    waiting: Callable[[], None],
) -> Plan | Unplanned:
    """Run the components of ``release``; the lookups hold the lookup lane.

    ``waiting`` hears each wait for the lane.
    """
    release_id, rerun = replan.release_id, replan.rerun
    lookups = lookup_components(
        context, session.lookups.lookup, source_errors(context), release_id
    )
    components = [
        *check_components(context),
        *session.lookups.serialized(lookups, waiting),
    ]
    runner = component_runner(context, components)
    forced = {MATCH} if release_id is not None else set[str]()
    again = forced if rerun is None else {*forced, *runner.with_dependents(rerun)}
    return next(iter(runner.run([release], again)))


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
        entry.refused = reason or Unreadable()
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
    category = "" if album.category is None else album.category.value
    decision = Decision(album, category, genres)
    entry.refused = None
    entry.album = album
    entry.changes = album_changes(decision, album.files, target, folder_rules(context))
    entry.stripped = stripped
    entry.choice = Choice(category, genres, replace=False) if kept is None else kept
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
