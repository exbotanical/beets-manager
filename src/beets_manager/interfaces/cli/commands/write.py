import shlex
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter

from beets_manager.core.lookup.sources import Sources
from beets_manager.interfaces.cli.options import Flag
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import beets_runtime, mutating

if TYPE_CHECKING:
    from beets_manager.core.library.retag import AlbumTags

app = App(name="write")


@app.default
def write(
    *query: str,
    dry_run: Flag = False,
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Rewrite the tags of library albums as the source of each release has them.

    An album of a source other than MusicBrainz first gets its source's ID fields
    and empty MusicBrainz ID fields; then each file whose tags would change is
    written, without a change to its audio.

    Parameters
    ----------
    query
        The beets query of the albums; without one, every album.
    dry_run
        Print each album's field changes and each file's tag changes, and change
        nothing.
    ctx
        The services of this invocation.

    """
    runtime = beets_runtime(ctx)
    library, retagger = runtime.open_retagger(Sources.of(ctx.sources))
    _ = ctx.resources.callback(library.close)
    selector = library.parse_query(shlex.join(query)) if query else None
    with mutating(ctx, lambda: library, dry_run=dry_run):
        retagged = [
            retagger.retag(album.id, write=not dry_run)
            for album in library.albums(selector)
        ]
    return _report(ctx, retagged, dry_run=dry_run)


def _report(
    context: AppContext, retagged: list[AlbumTags], *, dry_run: bool
) -> ExitCode:
    changed = [tags for tags in retagged if tags.changed]
    for tags in changed:
        lines = render.album_tags(tags)
        if dry_run:
            for line in lines:
                context.emit(line)
        else:
            context.emit_condensed((), lines)
    failed = [file for tags in retagged for file in tags.files if file.error]
    for file in failed:
        context.warn(f"{file.path}: {file.error}")
    written = sum(
        bool(file.changes) and not file.error for tags in changed for file in tags.files
    )
    summary = render.write_summary(
        written, len(changed), len(retagged) - len(changed), dry_run=dry_run
    )
    (context.warn if failed else context.notify)(summary)
    return ExitCode.FAILURE if failed else ExitCode.OK
