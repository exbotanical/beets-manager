import shlex
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import App, Parameter
from music_manager_runtime.errors import UsageError

from beets_manager.adapters.beets.groups import BeetsReleaseGroups
from beets_manager.core.lookup.groups import GroupLookup
from beets_manager.core.lookup.sources import Sources
from beets_manager.interfaces.cli.options import Flag
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.console import render
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import beets_runtime, mutating

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from beets_manager.core.library.records import AlbumRecord
    from beets_manager.core.library.rematch import AlbumRematch, Rematcher

app = App(name="rematch")

REMATCHING = "rematching library albums"


@app.default
def rematch(
    *query: str,
    keep: Annotated[str | None, Parameter(name=["--keep"])] = None,
    release_id: Annotated[str | None, Parameter(name=["--id", "-i"])] = None,
    dry_run: Flag = False,
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Set the sided field of library albums, and rematch their sided releases.

    Each album gets the field sided: True when every release of its release
    group has sides, as vinyl and cassette do. An album whose release has sides,
    of a group that has other releases, is matched against those releases, and
    gets the best one that keeps its track listing; an album that none fits keeps
    its release and is listed for review. Then each file moves to its path.

    Parameters
    ----------
    query
        The beets query of the albums; without one, every album.
    keep
        The beets query of the albums that keep their release, such as
        category:Jazz; they still get the field sided.
    release_id
        Rematch the one album that the query selects against this release, or
        the releases of this Discogs master or MusicBrainz release group, at any
        similarity; the album gets sided from the group.
    dry_run
        Print each album's changes, and change no file and no library album.
    ctx
        The services of this invocation.

    """
    if release_id is not None and keep is not None:
        message = "--keep cannot be given with --id"
        raise UsageError(message)
    runtime = beets_runtime(ctx)
    sources = Sources.of(ctx.sources).loaded(runtime.loaded_plugins())
    groups = GroupLookup(BeetsReleaseGroups(), ctx.settings.lookup.group_release_limit)
    scratch = (
        Path(ctx.resources.enter_context(tempfile.TemporaryDirectory()))
        if dry_run
        else None
    )
    library, rematcher = runtime.open_rematcher(sources, groups, scratch)
    _ = ctx.resources.callback(library.close)
    selector = library.parse_query(shlex.join(query)) if query else None
    albums = library.albums(selector)
    if release_id is not None and len(albums) != 1:
        message = f"--id takes exactly one album; the query selects {len(albums)}"
        raise UsageError(message)
    kept = library.albums(library.parse_query(keep)) if keep else []
    with mutating(ctx, lambda: library, dry_run=dry_run):
        if release_id is None:
            kept_ids = {album.id for album in kept}
            results = _rematch(ctx, rematcher, albums, kept_ids, write=not dry_run)
        else:
            results = [
                rematcher.rematch_to(albums[0].id, release_id, write=not dry_run)
            ]
    return _report(ctx, results, library.directory, dry_run=dry_run)


def _rematch(
    context: AppContext,
    rematcher: Rematcher,
    albums: Sequence[AlbumRecord],
    kept: Collection[int],
    *,
    write: bool,
) -> list[AlbumRematch]:
    progress = context.progress()
    progress.begin(REMATCHING, len(albums), 0, unit="albums")
    results: list[AlbumRematch] = []
    try:
        for album in albums:
            if context.shutdown.draining:
                break
            name = Path(f"{album.albumartist} - {album.album}")
            progress.started(name)
            results.append(
                rematcher.rematch(album.id, keep=album.id in kept, write=write)
            )
            progress.finished(name)
    finally:
        progress.end()
    return results


def _report(
    context: AppContext,
    results: list[AlbumRematch],
    library_dir: Path,
    *,
    dry_run: bool,
) -> ExitCode:
    for result in results:
        if not result.changed:
            continue
        lines = render.album_rematch(result, library_dir)
        if dry_run:
            for line in lines:
                context.emit(line)
        else:
            context.emit_condensed((), lines)
    reviews = [result for result in results if result.review]
    for result in reviews:
        context.warn(render.rematch_review(result))
    context.notify(render.rematch_summary(results, dry_run=dry_run))
    if not dry_run and any(result.moves for result in results):
        context.notify(render.rematch_shares(list(context.settings.share.targets)))
    return ExitCode.FAILURE if reviews else ExitCode.OK
