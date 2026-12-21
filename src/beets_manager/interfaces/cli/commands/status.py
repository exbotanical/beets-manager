from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter

from beets_manager.core.plan.plan import Plan, Skipped, judge, skip_none
from beets_manager.interfaces.cli.options import Excludes
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.plan import cached_plans, select_releases

app = App(name="status")


@app.default
def status(
    paths: list[Path] | None = None,
    /,
    *,
    exclude: Excludes = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Print the plan of each release from the cache, running nothing.

    Parameters
    ----------
    paths
        Releases, folders of releases, or globs of either; without any, the
        current directory. paths.ignore leaves folders out.
    exclude
        Leave out the release folders that this glob matches: a glob without a /
        matches a folder's name, any other glob its absolute path, in which *
        also matches /; repeatable.
    ctx
        The services of this invocation.

    """
    selection = select_releases(ctx, paths or [], exclude)
    specs, planned_releases = cached_plans(ctx, selection.releases)
    plans: list[Plan] = []
    for planned in planned_releases:
        if isinstance(planned, Skipped):
            ctx.warn(render.skipped_release(planned.path, planned.reason))
        else:
            plans.append(planned)
    if ctx.verbose:
        for plan in plans:
            for line in render.release_lines(
                judge(plan, skipping=skip_none), verbose=True
            ):
                ctx.emit(line)
    elif plans:
        for line in render.status_table(plans, specs):
            ctx.emit(line)
    return ExitCode.OK
