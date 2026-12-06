from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter

from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.context import AppContext
from beets_manager.cli.options import Excludes, SkipCheck
from beets_manager.cli.planning import (
    check_components,
    component_runner,
    emit_release,
    select_releases,
)
from beets_manager.plan.plan import Skipped, judge

if TYPE_CHECKING:
    from beets_manager.plan.plan import Verdict

app = App()


@app.default
def check(
    paths: list[Path] | None = None,
    /,
    *,
    exclude: Excludes = (),
    skip_check: SkipCheck = False,
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Check every file of each release, for malware, damage, and lossy transcodes.

    Parameters
    ----------
    paths
        Releases, folders of releases, or globs of either; without any, the
        current directory. paths.ignore leaves folders out.
    exclude
        Leave out the release folders that this glob matches: a glob without a /
        matches a folder's name, any other glob its absolute path, in which *
        also matches /; repeatable.
    skip_check
        Pass a release whose only failures are of checks that --skip-check skips:
        every check but malware and content.
    ctx
        The services of this invocation.

    """
    ctx.shutdown.drain_notice = (
        "finishing the files in progress; press Ctrl+C again to abort"
    )
    selection = select_releases(ctx, paths or [], exclude)
    runner = component_runner(ctx, check_components(ctx))
    verdicts: list[Verdict] = []
    skipped = len(selection.rejected)
    for planned in runner.run(selection.releases):
        if isinstance(planned, Skipped):
            ctx.warn(render.skipped_release(planned.path, planned.reason))
            skipped += 1
            continue
        verdict = judge(planned, skip_check=skip_check)
        verdicts.append(verdict)
        emit_release(ctx, verdict)
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    failed = skipped or not all(verdict.accepted for verdict in verdicts)
    (ctx.warn if failed else ctx.notify)(render.checks_summary(verdicts, skipped))
    return ExitCode.FAILURE if failed else ExitCode.OK
