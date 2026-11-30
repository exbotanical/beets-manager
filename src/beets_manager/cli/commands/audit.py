from typing import Annotated

from cyclopts import App, Parameter
from music_manager_runtime.scan import PathPatterns

from beets_manager.checks.checks import DecodeCheck, FlacCheck
from beets_manager.cli import render
from beets_manager.cli.codes import ExitCode, stopped_code
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import run_checks
from beets_manager.cli.library import live_library

app = App(name="audit")

# The checks that find damage done on disk after the import.
AUDIT_CHECKS = frozenset({DecodeCheck.name, FlacCheck.name})


@app.default
def audit(
    query: str | None = None,
    /,
    *,
    skip: Annotated[
        tuple[str, ...], Parameter(name=["--skip", "-s"], negative=())
    ] = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Decode the library's files, and test its FLAC files, to find damage.

    Parameters
    ----------
    query
        A beets query that selects the albums to audit, such as 'albumartist:Godz';
        without one, every album.
    skip
        Do not check files whose absolute path matches this glob; repeatable.
    ctx
        The services of this invocation.

    """
    library = live_library(ctx)
    selector = None if query is None else library.parse_query(query)
    albums = library.albums(selector)
    paths = [item.path for album in albums for item in library.album_items(album.id)]
    missing = [path for path in paths if not path.exists()]
    ctx.notify(render.audit_start(len(albums), len(paths)))
    for path in missing:
        ctx.emit(render.missing_file(path))
    present = [path for path in paths if path.exists()]
    report = run_checks(ctx, present, PathPatterns(skip), AUDIT_CHECKS)
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if report.failures or missing else ExitCode.OK
