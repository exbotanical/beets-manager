from typing import Annotated

from cyclopts import App, Parameter
from music_manager_runtime.scan import PathPatterns

from beets_manager.core.checks.checks import DecodeCheck, FlacCheck
from beets_manager.core.checks.overrides import AlbumOverrides
from beets_manager.workflows.codes import ExitCode, stopped_code
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.engines import run_checks
from beets_manager.workflows.library import live_library

app = App(name="audit")

# The checks that find damage done on disk after the import.
AUDIT_CHECKS = frozenset({DecodeCheck.name, FlacCheck.name})


@app.default
def audit(
    query: str | None = None,
    /,
    *,
    skip_check: Annotated[
        tuple[str, ...], Parameter(name=["--skip-check", "-s"], negative=())
    ] = (),
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Decode the library's files, and test its FLAC files, to find damage.

    A failure that the album's check_overrides field records for the file's
    current content is reported as overridden.

    Parameters
    ----------
    query
        A beets query that selects the albums to audit, such as 'albumartist:Godz';
        without one, every album.
    skip_check
        Exclude the files whose absolute path matches this glob from the decode and
        flac checks; repeatable.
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
    recorded = AlbumOverrides(albums).recorded
    report = run_checks(ctx, present, PathPatterns(skip_check), AUDIT_CHECKS, recorded)
    if (signal_code := stopped_code(ctx.shutdown)) is not None:
        return signal_code
    return ExitCode.FAILURE if report.failures or missing else ExitCode.OK
