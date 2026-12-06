import tempfile
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.errors import UsageError
from music_manager_runtime.metrics import MetricsRecorder

from beets_manager.adapter.beets.importer import IMPORT_OVERLAY
from beets_manager.adapter.beets.runtime import MUSICBRAINZ_PLUGIN, lookup_overlay
from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.context import AppContext
from beets_manager.cli.editor import FileEditor, ensure_terminal
from beets_manager.cli.engines import check_scanned, scan_folders
from beets_manager.cli.identify import UNMATCHED, identify_folders
from beets_manager.cli.library import (
    album_services,
    beets_runtime,
    folder_rules,
    mutating,
    replaced_directory,
    scratch_library,
)
from beets_manager.cli.selection import remove_stale, select_folders
from beets_manager.importing.apply import (
    ApplyReport,
    ApplyService,
    Verified,
    admit_plans,
    album_changes,
    values_in_use,
    verify_plans,
)
from beets_manager.importing.plan import PlanStore
from beets_manager.importing.propose import (
    FolderProposal,
    MusicBrainzStopped,
    ProposeService,
    blocks_import,
    resolve_folders,
)
from beets_manager.importing.questions import Decision, Questions, Skipped
from beets_manager.importing.replacement import replaced_target
from beets_manager.importing.transaction import AlbumTransaction
from beets_manager.importing.unmatched import UnmatchedStore
from beets_manager.journal.journal import album_journals
from beets_manager.library.backend import NoMatch

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets_manager.checks.checks import Finding
    from beets_manager.importing.apply import Refused
    from beets_manager.importing.plan import ImportPlan
    from beets_manager.library.backend import LibraryBackend, Matcher

app = App(name="import")

type Flag = Annotated[bool, Parameter(negative=())]
NO_PLANS = "no saved plans; run beets-manager import on the folders first"


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class ApplyOptions:
    """How the plans are applied.

    Parameters
    ----------
    apply
        Import each folder as its plan says, after asking about each album and
        waiting while the category and the genres of every album are edited in one
        file.
    dry_run
        With --apply, ask the questions, wait for the edited file, and print every
        change without making it.

    """

    apply: Flag = False
    dry_run: Flag = False


@Parameter(name="*")
@dataclass(frozen=True, kw_only=True)
class MatchOptions:
    """How the folders are matched.

    Parameters
    ----------
    release_id
        Match the one folder only against this MusicBrainz or Discogs release, at
        any similarity: a MusicBrainz release ID, or any text that contains one,
        such as its musicbrainz.org URL; or a Discogs release ID as 123, r123,
        [r123], or a discogs.com release URL.
    no_musicbrainz
        Match without MusicBrainz, as lookup.musicbrainz = false does.
    identify
        Ask for the release ID of each folder that import found no fitting
        release for, and propose the folder with each ID given, as --id does,
        until one passes or Enter skips the folder; q stops. Takes the PATH
        rules of --apply, and imports nothing.

    """

    release_id: Annotated[str | None, Parameter(name=["--id", "-i"])] = None
    no_musicbrainz: Flag = False
    identify: Flag = False


@dataclass(frozen=True, slots=True)
class _Request:
    paths: Sequence[Path]
    skip_check: Sequence[str]


@dataclass(frozen=True, slots=True)
class _Decided:
    """The answers about the verified plans, and the plans refused before them."""

    decisions: Sequence[Decision | Skipped]
    refused: Sequence[Refused]


DEFAULT_OPTIONS = ApplyOptions()
DEFAULT_MATCHING = MatchOptions()


@app.default
def import_folders(
    paths: list[Path] | None = None,
    /,
    *,
    options: ApplyOptions = DEFAULT_OPTIONS,
    matching: MatchOptions = DEFAULT_MATCHING,
    skip_check: Annotated[
        tuple[str, ...], Parameter(name=["--skip-check", "-s"], negative=())
    ] = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Check and match each folder and save a plan; with --apply, import the plans.

    Parameters
    ----------
    paths
        Album folders; without any, each folder in paths.downloads, or with
        --apply, each of those folders that has a saved plan. With --apply, a
        folder without a saved plan stands for each folder directly in it that
        has one, so --apply . applies every plan in the current directory; a
        folder that selects no plan is skipped.
    options
        How the plans are applied.
    matching
        How the folders are matched.
    skip_check
        Exclude the files whose absolute path matches this glob from every check,
        including the malware and content checks, and import them unchecked;
        repeatable. --apply checks the files again and skips each folder that
        has a file that fails, so give it the same globs as the import that saved
        the plans.
    ctx
        The services of this invocation.

    """
    request = _Request(paths or [], skip_check)
    if matching.identify:
        _reject_with_identify(options, matching)
        return identify_folders(
            ctx,
            request.paths,
            lambda folder, release_id: _propose(
                ctx,
                _Request([folder], skip_check),
                replace(matching, release_id=release_id),
            ),
        )
    if options.apply:
        if matching.release_id is not None or matching.no_musicbrainz:
            given = "--id" if matching.release_id is not None else "--no-musicbrainz"
            message = f"{given} cannot be given with --apply"
            raise UsageError(message)
        return _apply(ctx, request, dry_run=options.dry_run)
    if options.dry_run:
        message = "--dry-run needs --apply"
        raise UsageError(message)
    _remove_stale_records(ctx)
    return _propose(ctx, request, matching)


def _reject_with_identify(options: ApplyOptions, matching: MatchOptions) -> None:
    given = [
        name
        for name, set_ in (
            ("--apply", options.apply),
            ("--dry-run", options.dry_run),
            ("--id", matching.release_id is not None),
        )
        if set_
    ]
    if given:
        message = f"{given[0]} cannot be given with --identify"
        raise UsageError(message)


def _remove_stale_records(ctx: AppContext) -> None:
    store = UnmatchedStore(ctx.dirs.unmatched)
    stale = [folder for folder in store.folders() if not folder.exists()]
    remove_stale(ctx, store, stale, UNMATCHED, dry_run=False)


def _propose(ctx: AppContext, request: _Request, matching: MatchOptions) -> ExitCode:
    folders = resolve_folders(request.paths, ctx.settings.paths)
    release_id = matching.release_id
    if release_id is not None and len(folders) != 1:
        message = "--id takes exactly one folder"
        raise UsageError(message)
    lookup = ctx.settings.lookup
    musicbrainz = lookup.musicbrainz and not matching.no_musicbrainz
    engine, files = scan_folders(ctx, folders)
    ctx.notify(render.propose_start(folders, files))
    proposals: list[FolderProposal] = []
    stopped: MusicBrainzStopped | None = None
    with tempfile.TemporaryDirectory(prefix="beets-manager-") as scratch_dir:
        disabled = () if musicbrainz else (MUSICBRAINZ_PLUGIN,)
        library, matcher = scratch_library(
            ctx, Path(scratch_dir), lookup_overlay(lookup), disabled
        )
        service = ProposeService(
            library=library,
            matcher=matcher,
            plans=PlanStore(ctx.dirs.plans),
            unmatched=UnmatchedStore(ctx.dirs.unmatched),
            progress=ctx.progress(),
            shutdown=ctx.shutdown,
            audio_extensions=ctx.settings.check.audio_extensions,
            stop_after_musicbrainz_errors=lookup.stop_after_musicbrainz_errors,
            category_names=ctx.settings.vocabulary.category_names,
        )
        check = check_scanned(ctx, engine, files, request.skip_check)
        notes = [finding for finding in check.findings if not blocks_import(finding)]
        for outcome in service.propose(folders, files, check, release_id):
            if isinstance(outcome, MusicBrainzStopped):
                stopped = outcome
                continue
            proposals.append(outcome)
            _emit_proposal(ctx, outcome, notes)
    return _summarize_proposals(ctx, len(folders), proposals, stopped)


def _emit_proposal(
    ctx: AppContext, proposed: FolderProposal, notes: Sequence[Finding]
) -> None:
    folder = proposed.folder
    own = [note for note in notes if note.path.is_relative_to(folder)]
    ctx.emit_condensed(
        render.proposal(proposed, own, files=False),
        render.proposal(proposed, own, files=True),
    )


def _summarize_proposals(
    ctx: AppContext,
    folders: int,
    proposals: Sequence[FolderProposal],
    stopped: MusicBrainzStopped | None,
) -> ExitCode:
    failed = [proposal for proposal in proposals if proposal.plan is None]
    summary = render.propose_summary(
        folders, len(proposals), failed, stopped=stopped is not None
    )
    (ctx.warn if failed or stopped is not None else ctx.notify)(summary)
    for proposal in failed:
        ctx.notify_detail(render.failed_folder(proposal))
    if stopped is not None:
        ctx.warn(render.musicbrainz_stopped(stopped))
        for folder in stopped.remaining:
            ctx.notify_detail(f"  {folder}")
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if failed or stopped is not None else ExitCode.OK


def _apply(ctx: AppContext, request: _Request, *, dry_run: bool) -> ExitCode:
    ctx.shutdown.drain_notice = (
        "finishing the album in progress; press Ctrl+C again to abort"
    )
    if dry_run:
        with tempfile.TemporaryDirectory(prefix="beets-manager-") as scratch_dir:
            library, matcher = scratch_library(ctx, Path(scratch_dir))
            decided = _decisions(ctx, library, request, dry_run=True)
            report = _preview(ctx, library, matcher, decided.decisions)
    else:
        runtime = beets_runtime(ctx, IMPORT_OVERLAY)
        library, importer = runtime.open_importer()
        # The lock comes first: recovery may settle a plan before it is read.
        with mutating(ctx, lambda: library, dry_run=False):
            decided = _decisions(ctx, library, request, dry_run=False)
            transaction = AlbumTransaction(
                services=album_services(ctx, library),
                journals=album_journals(ctx.dirs.journals),
                importer=importer,
                abort_checkpoint=ctx.shutdown.checkpoint,
                metrics=MetricsRecorder(1),
            )
            service = ApplyService(transaction, ctx.progress(), ctx.shutdown)
            report = service.apply(decided.decisions)
    _summarize(ctx, report, decided, dry_run=dry_run)
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if decided.refused or report.failed else ExitCode.OK


def _summarize(
    ctx: AppContext, report: ApplyReport, decided: _Decided, *, dry_run: bool
) -> None:
    refused = decided.refused
    summary = render.apply_summary(report, refused=len(refused), dry_run=dry_run)
    (ctx.warn if refused or report.failed else ctx.notify)(summary)
    for folder in refused:
        ctx.notify_detail(render.skipped_folder(folder))
    if not ctx.quiet:
        for decision in decided.decisions:
            if isinstance(decision, Skipped):
                ctx.notify_detail(render.skipped_folder(decision))
    for failed in report.failed:
        ctx.notify_detail(render.failed_album(failed))


def _preview(
    ctx: AppContext,
    library: LibraryBackend,
    matcher: Matcher,
    decisions: Sequence[Decision | Skipped],
) -> ApplyReport:
    rules = folder_rules(ctx)
    previewed = 0
    for decision in decisions:
        if not isinstance(decision, Decision):
            continue
        plan = decision.plan
        sources = [planned.source for planned in plan.files]
        outcome = matcher.match(sources, plan.release_id)
        if isinstance(outcome, NoMatch):
            ctx.emit(render.album_unmatched(plan, outcome.reason))
            continue
        replacement = plan.replacement
        files = matcher.preview(None if replacement is None else replacement.album_id)
        target = (
            None
            if replacement is None
            else replaced_target(
                replacement.folder, library.directory, replaced_directory(ctx)
            )
        )
        for line in render.album_changes(album_changes(decision, files, target, rules)):
            ctx.emit(line)
        previewed += 1
    return ApplyReport(
        imported=previewed,
        skipped=len(decisions) - previewed,
        duration_seconds=0,
        interrupted=False,
        failed=(),
    )


def _decisions(
    ctx: AppContext, library: LibraryBackend, request: _Request, *, dry_run: bool
) -> _Decided:
    plans = _plans(ctx, request.paths, dry_run=dry_run)
    # The checks read every file, so a missing terminal is reported before them.
    ensure_terminal(ctx.stdin)
    verified = _verify(ctx, library, plans, request.skip_check)
    if not verified.passed:
        return _Decided([], verified.refused)
    return _Decided(
        _ask(ctx, library, verified.passed, dry_run=dry_run), verified.refused
    )


def _verify(
    ctx: AppContext,
    library: LibraryBackend,
    plans: Sequence[ImportPlan],
    skip_check: Sequence[str],
) -> Verified:
    """Check the folders of ``plans`` again, and refuse each that no longer fits."""
    admitted = admit_plans(plans, library.directory)
    _warn_refused(ctx, admitted.refused)
    if not admitted.passed:
        return admitted
    engine, files = scan_folders(ctx, [plan.folder for plan in admitted.passed])
    ctx.notify(render.apply_start(admitted.passed, files))
    check = check_scanned(ctx, engine, files, skip_check)
    ctx.shutdown.stop_if_draining()
    verified = verify_plans(admitted.passed, files, check)
    _warn_refused(ctx, verified.refused)
    return Verified(verified.passed, admitted.refused + verified.refused)


def _ask(
    ctx: AppContext,
    library: LibraryBackend,
    plans: Sequence[ImportPlan],
    *,
    dry_run: bool,
) -> list[Decision | Skipped]:
    prompter = ctx.prompter()
    editor = FileEditor(ctx.dirs.sheets, prompter, ctx.notify_detail, keep=dry_run)
    questions = Questions(
        prompter=prompter,
        editor=editor,
        say=ctx.notify_detail,
        aside=ctx.notify_detail_verbose,
        in_use=values_in_use(library),
        library=library,
    )
    decisions = questions.decide(plans)
    for decision in decisions:
        if isinstance(decision, Skipped):
            ctx.warn(render.skipped(decision))
    return decisions


def _warn_refused(ctx: AppContext, refused: Sequence[Refused]) -> None:
    for folder in refused:
        ctx.warn(render.skipped(folder))


def _plans(
    ctx: AppContext, paths: Sequence[Path], *, dry_run: bool
) -> list[ImportPlan]:
    store = PlanStore(ctx.dirs.plans)
    folders = select_folders(ctx, paths, store, "plan", dry_run=dry_run)
    if not folders:
        raise UsageError(NO_PLANS)
    return [store.load(folder) for folder in folders]
