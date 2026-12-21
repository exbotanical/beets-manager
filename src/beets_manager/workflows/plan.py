from functools import cache
from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import ensure_programs
from music_manager_runtime.scan import PathPatterns

from beets_manager.common.tools import Tool, programs
from beets_manager.core.checks.checks import CHECK_TYPES, TranscodeCheck
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.core.discs.decoder import PcmDecoder
from beets_manager.core.discs.verification import DiscVerifier
from beets_manager.core.plan.components.checks import (
    CheckComponent,
    Inspection,
    settings_digest,
)
from beets_manager.core.plan.components.discs import DiscVerifiedTranscodes
from beets_manager.core.plan.components.lookups import (
    CompletenessComponent,
    LibraryComponent,
    MatchComponent,
    SourceErrors,
)
from beets_manager.core.plan.runner import ComponentRunner
from beets_manager.core.releases.release import ReleaseScanner
from beets_manager.core.releases.selection import ReleaseSelector
from beets_manager.workflows.console import render
from beets_manager.workflows.engines import check_engine
from beets_manager.workflows.library import result_stores

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.core.checks.engine import CheckReport
    from beets_manager.core.plan.component import Component, Spec
    from beets_manager.core.plan.components.lookups import Lookup
    from beets_manager.core.plan.plan import Plan, Skipped, Verdict
    from beets_manager.core.releases.release import Release
    from beets_manager.core.releases.selection import Selection
    from beets_manager.workflows.context import AppContext


def release_scanner(context: AppContext) -> ReleaseScanner:
    settings = context.settings
    return ReleaseScanner(
        PathPatterns(settings.paths.ignore), settings.check.audio_extensions
    )


def select_releases(
    context: AppContext, paths: Sequence[Path], excludes: Sequence[str]
) -> Selection:
    """Select the releases of ``paths``, and warn of each folder that is not one."""
    selection = ReleaseSelector(release_scanner(context)).select(paths, excludes)
    for rejected in selection.rejected:
        context.warn(render.skipped_release(rejected.path, rejected.reason))
    if not selection.releases:
        context.notify(render.NO_RELEASE)
    return selection


def emit_release(context: AppContext, verdict: Verdict) -> None:
    """Print a release's lines; the log file records them as -v prints them."""
    context.emit_condensed(
        render.release_lines(verdict, verbose=False),
        render.release_lines(verdict, verbose=True),
    )


def check_components(context: AppContext) -> list[Component]:
    """Return one component per check, which share one run of the check engine.

    With check.transcode_disc_verification, the disc databases verify each
    release that fails the transcode check.
    """
    settings = context.settings.check
    engine = cache(lambda: check_engine(context, CheckSuite.from_settings(settings)))

    def starting(files: Sequence[ScannedFile]) -> None:
        context.notify(render.check_start(files, engine().workers))

    def report(checked: CheckReport) -> None:
        context.notify(render.check_summary(checked, deleted_on_import=True))

    inspection = Inspection(
        engine,
        release_scanner(context),
        starting,
        report,
        settings.transcode_max_share,
    )
    digest = settings_digest(settings)
    components = [CheckComponent(check, digest, inspection) for check in CHECK_TYPES]
    if not settings.transcode_disc_verification:
        return list(components)
    return [
        disc_verified(context, component)
        if component.check is TranscodeCheck
        else component
        for component in components
    ]


def disc_verified(context: AppContext, check: CheckComponent) -> Component:
    """Return ``check`` with the disc databases verifying each of its failures."""

    def decoder() -> PcmDecoder:
        tools = ensure_programs(
            programs([Tool.FFMPEG]), context.runner, context.search_path
        )
        return PcmDecoder(context.runner, tools.path(Tool.FFMPEG))

    def starting(release: Release) -> None:
        context.notify(render.verifying_discs(release.path))

    verifier = DiscVerifier(
        cache(decoder),
        context.disc_databases,
        context.settings.check.audio_extensions,
    )
    return DiscVerifiedTranscodes(check, verifier, context.shutdown, starting)


def lookup_components(
    context: AppContext,
    lookup: Callable[[], Lookup],
    errors: SourceErrors,
    release_id: str | None = None,
) -> list[Component]:
    match = MatchComponent(
        lookup=lookup,
        progress=context.progress(),
        shutdown=context.shutdown,
        errors=errors,
        audio_extensions=context.settings.check.audio_extensions,
        release_id=release_id,
    )
    return [match, CompletenessComponent(lookup), LibraryComponent(lookup)]


def source_errors(context: AppContext) -> SourceErrors:
    return SourceErrors(context.settings.lookup.stop_after_source_errors)


def component_runner(
    context: AppContext, components: Sequence[Component]
) -> ComponentRunner:
    return ComponentRunner(components, result_stores(context), context.shutdown)


def cached_plans(
    context: AppContext, releases: Sequence[Release]
) -> tuple[tuple[Spec, ...], list[Plan | Skipped]]:
    """Return the components' specs and each release's plan from the cache.

    Nothing runs and nothing is looked up.
    """
    components = [
        *check_components(context),
        *lookup_components(context, no_lookups, source_errors(context)),
    ]
    runner = component_runner(context, components)
    return runner.specs, list(runner.plans(releases))


def no_lookups() -> Lookup:
    message = "a plan from the cache looks nothing up"
    raise AssertionError(message)
