from functools import partial
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter

from beets_manager.actions import ActionRunner
from beets_manager.cache.maintenance import (
    ClearRows,
    PruneStale,
    clearable_rows,
    stale_rows,
)
from beets_manager.checks.suite import CheckSuite
from beets_manager.cli import render
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import check_engine
from beets_manager.cli.library import live_library, mutating
from beets_manager.runtime.errors import ExitCode

if TYPE_CHECKING:
    from beets_manager.actions import Action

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
    rows = clearable_rows(ctx.cache.stats(_versions(ctx)))
    return _maintain(ctx, ClearRows(ctx.cache, rows), dry_run=dry_run)


def _versions(context: AppContext) -> dict[str, str]:
    suite = CheckSuite.from_settings(context.settings.check)
    return check_engine(context, suite).registry.versions()


def _maintain(context: AppContext, action: Action, *, dry_run: bool) -> ExitCode:
    runner = ActionRunner(dry_run=dry_run, emit=context.emit, echo=True)
    with mutating(context, partial(live_library, context), dry_run=dry_run):
        _ = runner.run([action])
    return ExitCode.OK
