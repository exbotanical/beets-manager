import tempfile
from dataclasses import dataclass, field, replace
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Self

from music_manager_runtime.metrics import MetricsRecorder

from beets_manager.actions.import_.admission import (
    Admission,
    Refused,
    album_import,
    unchanged,
)
from beets_manager.actions.import_.apply import ApplyReport, ApplyService, ignore_album
from beets_manager.actions.import_.journal.journal import album_journals
from beets_manager.actions.import_.overrides import disc_verified, justified
from beets_manager.actions.import_.questions import Skipped
from beets_manager.actions.import_.strip import flac_stripper
from beets_manager.actions.import_.transaction import AlbumTransaction
from beets_manager.adapters.beets.importer import IMPORT_OVERLAY
from beets_manager.adapters.beets.sources import BeetsCatalog
from beets_manager.core.albums.vocabulary import Vocabulary
from beets_manager.core.lookup.sources import Sources
from beets_manager.core.plan.components.lookups import MATCH, Lookup
from beets_manager.core.plan.plan import Blocked, NotRun, judge
from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.workflows.codes import ExitCode, stopped_code
from beets_manager.workflows.console import render
from beets_manager.workflows.library import album_services, scratch_library
from beets_manager.workflows.plan import (
    check_components,
    component_runner,
    emit_release,
    lookup_components,
    release_scanner,
    source_errors,
)
from beets_manager.workflows.share import share_imported

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from beets_manager.actions.import_.apply import AlbumListener
    from beets_manager.actions.import_.questions import Decision
    from beets_manager.actions.import_.scope import RunScope
    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.adapters.beets.views import OverlayValue
    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.core.checks.overrides import Justify
    from beets_manager.core.library.backend import AlbumImporter, LibraryBackend
    from beets_manager.core.plan.plan import Plan, Skipping, Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.workflows.context import AppContext


@dataclass(slots=True)
class ImportSession:
    """The sources of one import, the live library, the lookups, and the justifier."""

    sources: Sources
    # None in a dry run, which changes only a scratch copy of the library.
    live: tuple[LibraryBackend, AlbumImporter] | None
    lookup: Callable[[], Lookup]
    justify: Justify


def _ignore_planned(planned: Verdict | Unplanned) -> None:
    del planned


@dataclass(frozen=True, slots=True)
class Planning:
    """The release ID that a match is forced to, and the failures accepted."""

    release_id: str | None
    skipping: Skipping


@dataclass(slots=True)
class Outcome:
    """What one import did: each release skipped for a failure, and the imports."""

    refused: list[Refused] = field(default_factory=list[Refused])
    report: ApplyReport | None = None
    declined: list[Skipped] = field(default_factory=list[Skipped])


@dataclass(frozen=True, slots=True)
class ProposingLibrary:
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


def import_overlay(context: AppContext) -> dict[str, OverlayValue]:
    """Return the beets options of an import: the importer's and the sources'."""
    sources = Sources.of(context.sources)
    return {**IMPORT_OVERLAY, **sources.options(context.settings.lookup)}


def start_session(
    context: AppContext, runtime: BeetsRuntime, justify: Justify, *, dry_run: bool
) -> ImportSession:
    sources = Sources.of(context.sources).loaded(runtime.loaded_plugins())
    # The live library opens first: the scratch copy turns off the backup that
    # beets makes before it migrates a library.
    live = None if dry_run else runtime.open_importer()

    @cache
    def lookup() -> Lookup:
        scratch = context.resources.enter_context(
            tempfile.TemporaryDirectory(prefix="beets-manager-")
        )
        library, matcher = scratch_library(context, runtime, Path(scratch), sources)
        return Lookup(library, matcher, BeetsCatalog())

    return ImportSession(sources, live, lookup, justify)


def plan_releases(  # noqa: PLR0913
    context: AppContext,
    session: ImportSession,
    releases: Sequence[Release],
    outcome: Outcome,
    planning: Planning,
    *,
    on_planned: Callable[[Verdict | Unplanned], None] = _ignore_planned,
) -> list[Verdict]:
    """Run the components of each release, and print its plan.

    ``on_planned`` receives each verdict, and each release left without a plan, as
    it is planned.
    """
    errors = source_errors(context)
    components = [
        *check_components(context),
        *lookup_components(context, session.lookup, errors, planning.release_id),
    ]
    runner = component_runner(context, components)
    verdicts: list[Verdict] = []
    rerun = (MATCH,) if planning.release_id is not None else ()
    for planned in runner.run(releases, rerun):
        if isinstance(planned, Unplanned):
            context.warn(render.skipped_release(planned.path, planned.reason))
            outcome.refused.append(Refused(planned.path, planned.reason))
            on_planned(planned)
            continue
        verdict = judge(planned, skipping=planning.skipping)
        emit_release(context, verdict)
        verdicts.append(verdict)
        on_planned(verdict)
    if (stopped := errors.stopped) is not None:
        _warn_stopped(context, stopped, errors.counts[stopped], verdicts)
    return verdicts


def replan(
    context: AppContext, session: ImportSession, release: Release, release_id: str
) -> Plan | Unplanned:
    """Plan ``release`` again, matching it against the release that the ID names."""
    components = [
        *check_components(context),
        *lookup_components(context, session.lookup, source_errors(context), release_id),
    ]
    runner = component_runner(context, components)
    return next(iter(runner.run([release], (MATCH,))))


def admitted_albums(
    context: AppContext,
    session: ImportSession,
    library: ProposingLibrary,
    accepted: Sequence[Verdict],
    outcome: Outcome,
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
            *justified(verdict, day, session.justify),
        )
        albums.append(replace(album, overrides=overrides))
    return albums


def apply_decisions(  # noqa: PLR0913
    context: AppContext,
    live: tuple[LibraryBackend, AlbumImporter],
    accepted: Sequence[Verdict],
    decisions: Sequence[Decision | Skipped],
    outcome: Outcome,
    *,
    on_album: AlbumListener = ignore_album,
) -> None:
    """Import each decided album into the live library, and record the report.

    ``on_album`` hears each album's release folder as its import starts and with
    its result.
    """
    library, importer = live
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

    service = ApplyService(
        transaction, context.progress(), context.shutdown, verify, on_album
    )
    outcome.report = service.apply(decisions)


def summarize(context: AppContext, outcome: Outcome, *, dry_run: bool) -> ExitCode:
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


def share_scope(
    context: AppContext, library: LibraryBackend, scope: RunScope, code: ExitCode
) -> ExitCode:
    """Share the albums of ``scope`` in each share target, as share_imported does.

    The result is ``code``, or a failure when ``code`` is a success and a target
    failed.
    """
    shared = share_imported(context, library, scope)
    return shared if code is ExitCode.OK else code


def refusal_reason(verdict: Verdict) -> str:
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
