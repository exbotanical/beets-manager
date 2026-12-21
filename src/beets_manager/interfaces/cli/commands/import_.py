from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.errors import UsageError

from beets_manager.actions.import_.admission import Refused
from beets_manager.actions.import_.apply import (
    ApplyReport,
    album_changes,
    values_in_use,
)
from beets_manager.actions.import_.manual import ManualDescriber
from beets_manager.actions.import_.questions import Decision, Questions, Skipped
from beets_manager.actions.import_.replacement import replaced_target
from beets_manager.actions.import_.scope import RunScope
from beets_manager.adapters.beets.manual import BeetsManualSheets
from beets_manager.core.lookup.sources import MANUAL
from beets_manager.core.plan.plan import skip_all, skip_none
from beets_manager.interfaces.cli.options import Excludes, Flag, SkipCheck
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.console.editor import FileEditor, ensure_terminal
from beets_manager.workflows.console.justify import justifier
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.identify import Replanner, identify_releases
from beets_manager.workflows.library import (
    beets_runtime,
    folder_rules,
    mutating,
    replaced_directory,
)
from beets_manager.workflows.plan import select_releases
from beets_manager.workflows.session import (
    ImportSession,
    Outcome,
    Planning,
    ProposingLibrary,
    admitted_albums,
    apply_decisions,
    import_overlay,
    plan_releases,
    refusal_reason,
    replan,
    share_scope,
    start_session,
    summarize,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.core.library.backend import AlbumImporter, LibraryBackend
    from beets_manager.core.plan.plan import Plan, Skipping, Verdict
    from beets_manager.core.plan.plan import Skipped as Unplanned
    from beets_manager.core.releases.release import Release

app = App(name="import")

DRAIN_NOTICE = "finishing the album in progress; press Ctrl+C again to abort"


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class LookupOptions:
    """How the releases are matched.

    Parameters
    ----------
    release_id
        Match the one release only against this release, at any similarity: a
        MusicBrainz release ID, or any text that contains one, such as its
        musicbrainz.org URL; or a Discogs release ID as 123, r123, [r123], or a
        discogs.com release URL.
    identify
        Ask for the release ID of each release that no release fits, and match
        it with each ID given, as --id does, until its plan is accepted or Enter
        skips it; m describes the release in a sheet instead, and q stops asking.
        Needs a terminal.

    """

    release_id: Annotated[str | None, Parameter(name=["--id", "-i"])] = None
    identify: Flag = False


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class ImportOptions:
    """Which plans are imported, and how.

    Parameters
    ----------
    dry_run
        Ask the questions, wait for the edited file, and print every change
        without making it.
    skip_check
        Accept a plan despite the failures of every check but malware and
        content, and of its completeness; nothing accepts a failed match. Each
        check whose failures it accepts asks for a justification, which the
        album's check_overrides field records.
    reason
        Justify each check override with this text, and ask nothing.

    """

    dry_run: Flag = False
    skip_check: SkipCheck = False
    reason: str | None = None


DEFAULT_LOOKUP = LookupOptions()
DEFAULT_OPTIONS = ImportOptions()


@app.default
def import_releases(
    paths: list[Path] | None = None,
    /,
    *,
    exclude: Excludes = (),
    options: ImportOptions = DEFAULT_OPTIONS,
    lookup: LookupOptions = DEFAULT_LOOKUP,
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Plan each release, then import every release whose plan is accepted.

    A plan is accepted when every component passes: each check, the match, the
    completeness, and the library. The components without a fresh cached result
    run first; then one edited file sets the category and the genres of every
    album that the questions keep.

    Parameters
    ----------
    paths
        Releases, folders of releases, or globs of either; without any, the
        current directory. paths.ignore leaves folders out.
    exclude
        Leave out the release folders that this glob matches: a glob without a /
        matches a folder's name, any other glob its absolute path, in which *
        also matches /; repeatable.
    options
        Which plans are imported, and how.
    lookup
        How the releases are matched.
    ctx
        The services of this invocation.

    """
    dry_run, skip_check = options.dry_run, options.skip_check
    _reject(lookup, dry_run=dry_run)
    ensure_terminal(ctx.stdin)
    selection = select_releases(ctx, paths or [], exclude)
    if lookup.release_id is not None and len(selection.releases) != 1:
        message = "--id takes exactly one release"
        raise UsageError(message)
    justify = justifier(ctx, options.reason, overriding=skip_check).justify
    runtime = beets_runtime(ctx, import_overlay(ctx))
    session = start_session(ctx, runtime, justify, dry_run=dry_run)
    scope = RunScope(tuple(selection.releases))
    outcome = Outcome([Refused(r.path, r.reason) for r in selection.rejected])
    skipping = skip_all if skip_check else skip_none
    planning = Planning(lookup.release_id, skipping)
    verdicts = plan_releases(ctx, session, scope.releases, outcome, planning)
    if lookup.identify:
        verdicts = _identify(ctx, session, verdicts, skipping=skipping)
    if ctx.shutdown.draining:
        return summarize(ctx, outcome, dry_run=dry_run)
    return _apply(ctx, session, scope, verdicts, outcome)


def _reject(lookup: LookupOptions, *, dry_run: bool) -> None:
    if lookup.identify and (dry_run or lookup.release_id is not None):
        given = "--dry-run" if dry_run else "--id"
        message = f"{given} cannot be given with --identify"
        raise UsageError(message)


def _identify(
    context: AppContext,
    session: ImportSession,
    verdicts: list[Verdict],
    *,
    skipping: Skipping,
) -> list[Verdict]:
    def rerun(release: Release, release_id: str) -> Plan | Unplanned:
        return replan(context, session, release, release_id)

    def describe(release: Release) -> str:
        editor = FileEditor(
            context.dirs.sheets, context.prompter(), context.notify_detail, keep=False
        )
        sheets = BeetsManualSheets(context.dirs.manual_releases)
        audio = release.audio(context.settings.check.audio_extensions)
        return ManualDescriber(sheets, editor).describe(audio)

    manual = describe if MANUAL in session.sources.enabled else None
    return identify_releases(
        context,
        verdicts,
        Replanner(rerun, manual),
        session.sources,
        skipping=skipping,
    )


def _apply(
    context: AppContext,
    session: ImportSession,
    scope: RunScope,
    verdicts: Sequence[Verdict],
    outcome: Outcome,
) -> ExitCode:
    """Import every accepted plan and summarize; a dry run previews, holding no lock.

    The share step then shares only the albums of ``scope`` that this run imported,
    and removes the links of the albums that it replaced.
    """
    for verdict in verdicts:
        if not verdict.accepted:
            refusal = Refused(verdict.plan.release.path, refusal_reason(verdict))
            outcome.refused.append(refusal)
    accepted = [verdict for verdict in verdicts if verdict.accepted]
    context.shutdown.drain_notice = DRAIN_NOTICE
    if session.live is None:
        if accepted:
            _preview(context, session, accepted, outcome)
        return summarize(context, outcome, dry_run=True)
    live = session.live
    # The lock comes first: recovery may import a release before it is admitted.
    with mutating(context, lambda: live[0], dry_run=False):
        if accepted:
            _import(context, session, live, accepted, outcome)
        code = summarize(context, outcome, dry_run=False)
        report = outcome.report
        run = (
            scope if report is None else scope.imported(report.albums, report.replaced)
        )
        return share_scope(context, live[0], run, code)


def _import(
    context: AppContext,
    session: ImportSession,
    live: tuple[LibraryBackend, AlbumImporter],
    accepted: Sequence[Verdict],
    outcome: Outcome,
) -> None:
    proposing = ProposingLibrary.of(context, live[0])
    albums = admitted_albums(context, session, proposing, accepted, outcome)
    decisions = _ask(context, proposing, albums, outcome, dry_run=False)
    apply_decisions(context, live, accepted, decisions, outcome)


def _ask(
    context: AppContext,
    library: ProposingLibrary,
    albums: Sequence[AlbumImport],
    outcome: Outcome,
    *,
    dry_run: bool,
) -> list[Decision | Skipped]:
    if not albums:
        return []
    prompter = context.prompter()
    editor = FileEditor(
        context.dirs.sheets, prompter, context.notify_detail, keep=dry_run
    )
    questions = Questions(
        prompter=prompter,
        editor=editor,
        say=context.notify_detail,
        aside=context.notify_detail_verbose,
        in_use=values_in_use(library.backend, library.vocabulary),
        library=library.backend,
    )
    decisions = questions.decide(albums)
    for decision in decisions:
        if isinstance(decision, Skipped):
            context.warn(render.skipped_release(decision.album.folder, decision.reason))
            outcome.declined.append(decision)
    return decisions


def _preview(
    context: AppContext,
    session: ImportSession,
    accepted: Sequence[Verdict],
    outcome: Outcome,
) -> None:
    library = session.lookup().library
    proposing = ProposingLibrary.of(context, library)
    albums = admitted_albums(context, session, proposing, accepted, outcome)
    decisions = _ask(context, proposing, albums, outcome, dry_run=True)
    rules = folder_rules(context)
    previewed = 0
    for decision in decisions:
        if not isinstance(decision, Decision):
            continue
        album = decision.album
        replacement = album.replacement
        target = (
            None
            if replacement is None
            else replaced_target(
                replacement.folder, library.directory, replaced_directory(context)
            )
        )
        changes = album_changes(decision, album.files, target, rules)
        for line in render.album_changes(changes):
            context.emit(line)
        previewed += 1
    outcome.report = ApplyReport(
        imported=previewed,
        declined=len(decisions) - previewed,
        duration_seconds=0,
        interrupted=False,
        failed=(),
    )
