from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter

from beets_manager.checks.suite import CheckSuite
from beets_manager.cli import render
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import check_engine
from beets_manager.runtime.errors import ExitCode
from beets_manager.runtime.fs import PathPatterns

app = App()


@app.default
def check(
    paths: list[Path],
    /,
    *,
    skip: Annotated[
        tuple[str, ...], Parameter(name=["--skip", "-s"], negative=())
    ] = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Check every file in each PATH and print one line per failure or warning.

    Parameters
    ----------
    paths
        Files or directories; directories are followed through symlinks.
    skip
        Do not check files whose absolute path matches this glob, in which * also
        matches /; repeat for more globs.
    ctx
        The services of this invocation.

    """
    ctx.shutdown.drain_notice = (
        "finishing the files in progress; press Ctrl+C again to abort"
    )
    engine = check_engine(ctx, CheckSuite.from_settings(ctx.settings.check))
    files = engine.scan(paths, PathPatterns(skip))
    ctx.notify(render.check_start(files, engine.workers))
    report = engine.check(files)
    for line in render.check_findings(report):
        ctx.emit(line)
    ctx.notify(render.check_summary(report))
    if (signal_code := ctx.shutdown.exit_code()) is not None:
        return signal_code
    return ExitCode.FAILURE if report.failures else ExitCode.OK
