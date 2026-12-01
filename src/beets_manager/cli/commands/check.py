from pathlib import Path
from typing import Annotated

from cyclopts import App, Parameter
from music_manager_runtime.scan import PathPatterns

from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import run_checks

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
    report = run_checks(ctx, paths, PathPatterns(skip), deleted_on_import=True)
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if report.failures else ExitCode.OK
