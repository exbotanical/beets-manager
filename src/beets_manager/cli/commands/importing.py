import tempfile
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Self

from cyclopts import App, Parameter
from music_manager_runtime.errors import UsageError
from music_manager_runtime.metrics import MetricsRecorder

from beets_manager.adapter.beets.importer import IMPORT_OVERLAY
from beets_manager.adapter.beets.manual import BeetsManualSheets
from beets_manager.adapter.beets.sources import BeetsCatalog
from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.commands.share import share_imported
from beets_manager.cli.context import AppContext
from beets_manager.cli.editor import FileEditor, ensure_terminal
from beets_manager.cli.identify import Replanner, identify_releases
from beets_manager.cli.justify import Justifier, justifier
from beets_manager.cli.library import (
    album_services,
    beets_runtime,
    folder_rules,
    mutating,
    replaced_directory,
    scratch_library,
)
from beets_manager.cli.options import Excludes, Flag, SkipCheck
from beets_manager.cli.planning import (
    check_components,
    component_runner,
    emit_release,
    lookup_components,
    release_scanner,
    select_releases,
    source_errors,
)
from beets_manager.importing.admission import (
    Admission,
    Refused,
    album_import,
    unchanged,
)
from beets_manager.importing.apply import (
    ApplyReport,
    ApplyService,
    album_changes,
    values_in_use,
)
from beets_manager.importing.manual import ManualDescriber
from beets_manager.importing.overrides import disc_verified, justified
from beets_manager.importing.questions import Decision, Questions, Skipped
from beets_manager.importing.replacement import replaced_target
from beets_manager.importing.scope import RunScope
from beets_manager.importing.stripping import flac_stripper
from beets_manager.importing.transaction import AlbumTransaction
from beets_manager.importing.vocabulary import Vocabulary
from beets_manager.journal.journal import album_journals
from beets_manager.lookup.sources import MANUAL, Sources
from beets_manager.plan.components.lookups import MATCH, Lookup
from beets_manager.plan.plan import Blocked, NotRun, Plan, judge
from beets_manager.plan.plan import Skipped as Unplanned

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from beets_manager.importing.album import AlbumImport
    from beets_manager.library.backend import AlbumImporter, LibraryBackend
    from beets_manager.plan.plan import Verdict
    from beets_manager.releases.release import Release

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


@dataclass(slots=True)
class _Session:
    """The sources of one import, the live library, the lookups, and the justifier."""

    sources: Sources
    # None in a dry run, which changes only a scratch copy of the library.
    live: tuple[LibraryBackend, AlbumImporter] | None
    lookup: Callable[[], Lookup]
    justifier: Justifier


@dataclass(slots=True)
class _Outcome:
    """What one import did: each release skipped for a failure, and the imports."""

    refused: list[Refused] = field(default_factory=list[Refused])
    report: ApplyReport | None = None
    declined: list[Skipped] = field(default_factory=list[Skipped])


@dataclass(frozen=True, slots=True)
class _Planning:
    release_id: str | None
    skip_check: bool


@dataclass(frozen=True, slots=True)
class _Library:
    """The library that the import proposes from, and its vocabulary."""

    backend: LibraryBackend
    vocabulary: Vocabulary

    @classmethod
    def of(cls, context: AppContext, backend: LibraryBackend) -> Self:
        settings = context.settings.vocabulary
        vocabulary = Vocabulary.of(
            backend.albums(), settings.category_names, settings.denied_genres
        )
        return cls(backend, vocabulary)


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
    sources = Sources.of(ctx.sources)
    selection = select_releases(ctx, paths or [], exclude)
    if lookup.release_id is not None and len(selection.releases) != 1:
        message = "--id takes exactly one release"
        raise UsageError(message)
    session = _start(
        ctx,
        sources,
        justifier(ctx, options.reason, overriding=skip_check),
        dry_run=dry_run,
    )
    scope = RunScope(tuple(selection.releases))
    outcome = _Outcome([Refused(r.path, r.reason) for r in selection.rejected])
    planning = _Planning(lookup.release_id, skip_check=skip_check)
    verdicts = _plan(ctx, session, scope, planning, outcome)
    if lookup.identify:
        verdicts = _identify(ctx, session, verdicts, skip_check=skip_check)
    if ctx.shutdown.draining:
        return _summarize(ctx, outcome, dry_run=dry_run)
    return _apply(ctx, session, scope, verdicts, outcome)


def _reject(lookup: LookupOptions, *, dry_run: bool) -> None:
    if lookup.identify and (dry_run or lookup.release_id is not None):
        given = "--dry-run" if dry_run else "--id"
        message = f"{given} cannot be given with --identify"
        raise UsageError(message)


def _start(
    context: AppContext, sources: Sources, justifier: Justifier, *, dry_run: bool
) -> _Session:
    overlay = {**IMPORT_OVERLAY, **sources.options(context.settings.lookup)}
    runtime = beets_runtime(context, overlay)
    loaded = sources.loaded(runtime.loaded_plugins())
    # The live library opens first: the scratch copy turns off the backup that
    # beets makes before it migrates a library.
    live = None if dry_run else runtime.open_importer()

    @cache
    def lookup() -> Lookup:
        scratch = context.resources.enter_context(
            tempfile.TemporaryDirectory(prefix="beets-manager-")
        )
        library, matcher = scratch_library(context, runtime, Path(scratch), loaded)
        return Lookup(library, matcher, BeetsCatalog())

    return _Session(loaded, live, lookup, justifier)


def _plan(
    context: AppContext,
    session: _Session,
    scope: RunScope,
    planning: _Planning,
    outcome: _Outcome,
) -> list[Verdict]:
    """Run the components of each release of ``scope``, and print its plan."""
    errors = source_errors(context)
    components = [
        *check_components(context),
        *lookup_components(context, session.lookup, errors, planning.release_id),
    ]
    runner = component_runner(context, components)
    verdicts: list[Verdict] = []
    rerun = (MATCH,) if planning.release_id is not None else ()
    for planned in runner.run(scope.releases, rerun):
        if isinstance(planned, Unplanned):
            context.warn(render.skipped_release(planned.path, planned.reason))
            outcome.refused.append(Refused(planned.path, planned.reason))
            continue
        verdict = judge(planned, skip_check=planning.skip_check)
        emit_release(context, verdict)
        verdicts.append(verdict)
    if (stopped := errors.stopped) is not None:
        _warn_stopped(context, stopped, errors.counts[stopped], verdicts)
    return verdicts


def _warn_stopped(
    context: AppContext, label: str, count: int, verdicts: Sequence[Verdict]
) -> None:
    remaining = [
        verdict.plan.release.path
        for verdict in verdicts
        if isinstance(verdict.plan.states[MATCH], NotRun)
    ]
    context.warn(render.source_stopped(label, count, len(remaining)))
    for path in remaining:
        context.notify_detail(f"  {path}")


def _identify(
    context: AppContext,
    session: _Session,
    verdicts: list[Verdict],
    *,
    skip_check: bool,
) -> list[Verdict]:
    def rerun(release: Release, release_id: str) -> Plan | Unplanned:
        components = [
            *check_components(context),
            *lookup_components(
                context, session.lookup, source_errors(context), release_id
            ),
        ]
        runner = component_runner(context, components)
        return next(iter(runner.run([release], (MATCH,))))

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
        skip_check=skip_check,
    )


def _apply(
    context: AppContext,
    session: _Session,
    scope: RunScope,
    verdicts: Sequence[Verdict],
    outcome: _Outcome,
) -> ExitCode:
    """Import every accepted plan and summarize; a dry run previews, holding no lock.

    The share step then shares only the albums of ``scope`` that this run imported,
    and removes the links of the albums that it replaced.
    """
    for verdict in verdicts:
        if not verdict.accepted:
            outcome.refused.append(Refused(verdict.plan.release.path, _why(verdict)))
    accepted = [verdict for verdict in verdicts if verdict.accepted]
    context.shutdown.drain_notice = DRAIN_NOTICE
    if session.live is None:
        if accepted:
            _preview(context, session, accepted, outcome)
        return _summarize(context, outcome, dry_run=True)
    live = session.live
    # The lock comes first: recovery may import a release before it is admitted.
    with mutating(context, lambda: live[0], dry_run=False):
        if accepted:
            _import(context, session, live, accepted, outcome)
        code = _summarize(context, outcome, dry_run=False)
        report = outcome.report
        run = (
            scope if report is None else scope.imported(report.albums, report.replaced)
        )
        return _share(context, live[0], run, code)


def _import(
    context: AppContext,
    session: _Session,
    live: tuple[LibraryBackend, AlbumImporter],
    accepted: Sequence[Verdict],
    outcome: _Outcome,
) -> None:
    library, importer = live
    proposing = _Library.of(context, library)
    albums = _albums(context, session, proposing, accepted, outcome)
    decisions = _ask(context, proposing, albums, outcome, dry_run=False)
    transaction = AlbumTransaction(
        services=album_services(context, library),
        journals=album_journals(context.dirs.journals),
        importer=importer,
        stripper=flac_stripper(context.runner, context.search_path),
        abort_checkpoint=context.shutdown.checkpoint,
        metrics=MetricsRecorder(1),
    )
    scanner = release_scanner(context)
    releases = {v.plan.release.path: v.plan.release for v in accepted}

    def verify(album: AlbumImport) -> str | None:
        return unchanged(scanner, releases[album.folder])

    service = ApplyService(transaction, context.progress(), context.shutdown, verify)
    outcome.report = service.apply(decisions)


def _albums(
    context: AppContext,
    session: _Session,
    library: _Library,
    accepted: Sequence[Verdict],
    outcome: _Outcome,
) -> list[AlbumImport]:
    """Return the imports of the admitted plans, hashing each release's files.

    Each check failure that a plan's verdict overrides is justified first, and
    each transcode failure that the disc databases verified is justified by their
    evidence.
    """
    scanner = release_scanner(context)
    plans = [verdict.plan for verdict in accepted]
    verdicts = {verdict.plan.release.path: verdict for verdict in accepted}
    admitted, refused = Admission(session.sources, scanner).admit(plans)
    outcome.refused.extend(refused)
    for refusal in refused:
        context.warn(render.skipped_release(refusal.folder, refusal.reason))
    albums: list[AlbumImport] = []
    for plan in admitted:
        try:
            album = album_import(
                plan, library.backend, library.vocabulary, session.sources
            )
        except OSError:
            reason = unchanged(scanner, plan.release) or "its files cannot be read"
            context.warn(render.skipped_release(plan.release.path, reason))
            outcome.refused.append(Refused(plan.release.path, reason))
            continue
        if album.denied_genres:
            context.notify_detail_verbose(
                render.denied_genres_line(album.folder, album.denied_genres)
            )
        verdict = verdicts[album.folder]
        day = context.started.date()
        overrides = (
            *disc_verified(verdict.plan, day),
            *justified(verdict, day, session.justifier.justify),
        )
        albums.append(replace(album, overrides=overrides))
    return albums


def _ask(
    context: AppContext,
    library: _Library,
    albums: Sequence[AlbumImport],
    outcome: _Outcome,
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
    session: _Session,
    accepted: Sequence[Verdict],
    outcome: _Outcome,
) -> None:
    library = session.lookup().library
    proposing = _Library.of(context, library)
    albums = _albums(context, session, proposing, accepted, outcome)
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


def _summarize(context: AppContext, outcome: _Outcome, *, dry_run: bool) -> ExitCode:
    report = outcome.report or ApplyReport(
        imported=0, declined=0, duration_seconds=0, interrupted=False, failed=()
    )
    refused = outcome.refused
    failed = bool(refused or report.failed or report.vanished)
    summary = render.apply_summary(report, refused=len(refused), dry_run=dry_run)
    (context.warn if failed else context.notify)(summary)
    for refusal in refused:
        context.notify_detail(render.skipped_line(refusal.folder, refusal.reason))
    for vanished in report.vanished:
        context.notify_detail(render.skipped_line(vanished.folder, vanished.reason))
    if not context.quiet:
        for declined in outcome.declined:
            context.notify_detail(
                render.skipped_line(declined.album.folder, declined.reason)
            )
    for album in report.failed:
        context.notify_detail(render.failed_album(album))
    if (signal_code := stopped_code(context.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if failed else ExitCode.OK


def _share(
    context: AppContext, library: LibraryBackend, scope: RunScope, code: ExitCode
) -> ExitCode:
    """Share the albums of ``scope`` in each share target, if share_on_import.

    An import that a signal stopped shares nothing. The result is ``code``, or a
    failure when ``code`` is a success and a target failed.
    """
    sharing = context.settings.import_.share_on_import and scope.albums
    if not sharing or context.shutdown.draining:
        return code
    shared = share_imported(context, library, scope)
    return shared if code is ExitCode.OK else code


def _why(verdict: Verdict) -> str:
    """Name each component that stops the import, except those that it blocks."""
    plan = verdict.plan
    reasons: list[str] = []
    for name in verdict.blocking:
        state = plan.states[name]
        if isinstance(state, NotRun):
            reasons.append(f"{name} did not run")
        elif not isinstance(state, Blocked):
            reasons.append(f"{name} failed")
    return "; ".join(reasons)
