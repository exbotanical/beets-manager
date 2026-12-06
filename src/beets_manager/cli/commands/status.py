from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter

from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode
from beets_manager.cli.context import AppContext
from beets_manager.cli.options import Excludes
from beets_manager.cli.planning import (
    check_components,
    component_runner,
    lookup_components,
    select_releases,
    source_errors,
)
from beets_manager.plan.plan import Plan, Skipped, judge

if TYPE_CHECKING:
    from beets_manager.plan.components.lookups import Lookup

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
    components = [
        *check_components(ctx),
        *lookup_components(ctx, _no_lookups, source_errors(ctx)),
    ]
    runner = component_runner(ctx, components)
    plans: list[Plan] = []
    for planned in runner.plans(selection.releases):
        if isinstance(planned, Skipped):
            ctx.warn(render.skipped_release(planned.path, planned.reason))
        else:
            plans.append(planned)
    if ctx.verbose:
        for plan in plans:
            for line in render.release_lines(
                judge(plan, skip_check=False), verbose=True
            ):
                ctx.emit(line)
    elif plans:
        for line in render.status_table(plans, runner.specs):
            ctx.emit(line)
    return ExitCode.OK


def _no_lookups() -> Lookup:
    message = "status looks nothing up"
    raise AssertionError(message)
