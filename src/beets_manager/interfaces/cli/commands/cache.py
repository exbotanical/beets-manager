from functools import partial
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.actions import ActionRunner
from music_manager_runtime.dependencies import inspect_programs

from beets_manager.common.tools import programs
from beets_manager.core.cache.maintenance import (
    ClearRows,
    PruneStale,
    clearable_rows,
    stale_rows,
)
from beets_manager.core.cache.store import AnalyzerVersions
from beets_manager.core.checks.analyzers import AnalyzerContext
from beets_manager.core.checks.facts import (
    analyzer_types,
    analyzer_versions,
    version_tools,
)
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import live_library, mutating

if TYPE_CHECKING:
    from music_manager_runtime.actions import Action

app = App(name="cache", help="Show the measurement cache, or delete rows of it.")

type Context = Annotated[AppContext, Parameter(parse=False)]
type DryRun = Annotated[bool, Parameter(negative=())]


@app.command(name="stats")
def stats(*, ctx: Context) -> ExitCode:
    """Print the current and stale rows of each analyzer, and the cache's size.

    Parameters
    ----------
    ctx
        The services of this invocation.

    """
    versions = _versions(ctx)
    cache_stats = ctx.cache.stats(versions)
    for line in render.cache_stats(cache_stats):
        ctx.emit(line)
    ctx.notify(render.cache_summary(cache_stats, ctx.dirs.cache_db))
    return ExitCode.OK


@app.command(name="prune")
def prune(*, dry_run: DryRun = False, ctx: Context) -> ExitCode:
    """Delete the rows that no current analyzer version reads; keep malware results.

    Parameters
    ----------
    dry_run
        Print what would be deleted and delete nothing.
    ctx
        The services of this invocation.

    """
    versions = _versions(ctx)
    rows = stale_rows(ctx.cache.stats(versions))
    return _maintain(ctx, PruneStale(ctx.cache, versions, rows), dry_run=dry_run)


@app.command(name="clear")
def clear(*, dry_run: DryRun = False, ctx: Context) -> ExitCode:
    """Delete every row except the malware results, which are permanent.

    Parameters
    ----------
    dry_run
        Print what would be deleted and delete nothing.
    ctx
        The services of this invocation.

    """
    rows = clearable_rows(ctx.cache.stats(AnalyzerVersions({})))
    return _maintain(ctx, ClearRows(ctx.cache, rows), dry_run=dry_run)


def _versions(context: AppContext) -> AnalyzerVersions:
    measurements = CheckSuite.from_settings(context.settings.check).measurements()
    kinds = analyzer_types(measurements)
    report = inspect_programs(
        programs((), version_tools(kinds)), context.runner, context.search_path
    )
    _ = report.ensure()
    analyzers = AnalyzerContext(
        context.runner, report, context.settings.check, context.warn
    )
    return analyzer_versions(kinds, analyzers)


def _maintain(context: AppContext, action: Action, *, dry_run: bool) -> ExitCode:
    runner = ActionRunner(dry_run=dry_run, emit=context.emit, echo=True)
    with mutating(context, partial(live_library, context), dry_run=dry_run):
        _ = runner.run([action])
    return ExitCode.OK
