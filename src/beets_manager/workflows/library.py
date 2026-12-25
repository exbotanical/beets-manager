from contextlib import closing, contextmanager
from typing import TYPE_CHECKING

from music_manager_runtime.lock import Flock

from beets_manager.actions.import_.journal.journal import album_journals
from beets_manager.actions.import_.journal.recovery import AlbumRecovery
from beets_manager.actions.import_.mime import mime_type_reader
from beets_manager.actions.import_.phase import AlbumServices, FolderRules
from beets_manager.actions.import_.scope import RunScope
from beets_manager.adapters.beets.compatibility import BeetsGuard
from beets_manager.adapters.beets.groups import BeetsReleaseGroups
from beets_manager.adapters.beets.runtime import NO_OVERLAY, Additions, BeetsRuntime
from beets_manager.core.lookup.groups import GroupLookup
from beets_manager.core.lookup.sources import MANUAL
from beets_manager.core.plan.component import Store
from beets_manager.core.plan.store import ResultStore
from beets_manager.workflows.console import render
from beets_manager.workflows.share import share_imported

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Mapping, Sequence
    from pathlib import Path

    from beets_manager.actions.import_.journal.recovery import RecoveredAlbum
    from beets_manager.adapters.beets.gateway import OpenLibrary
    from beets_manager.adapters.beets.views import OverlayValue
    from beets_manager.core.library.backend import LibraryBackend, Matcher
    from beets_manager.core.lookup.sources import Sources
    from beets_manager.workflows.context import AppContext

COPYING = "copying the beets library"
RUN_STAMP = "%Y%m%dT%H%M%S"


def beets_runtime(
    context: AppContext,
    overlay: Mapping[str, OverlayValue] = NO_OVERLAY,
) -> BeetsRuntime:
    guard = BeetsGuard(context.runner, context.search_path, context.warn)
    beets = context.settings.beets
    manual = {f"{MANUAL.name}.directory": str(context.dirs.manual_releases)}
    return BeetsRuntime.start(
        beets,
        context.redactor,
        guard,
        {**overlay, **manual},
        Additions(
            plugins=(MANUAL.name,),
            sources=context.sources,
        ),
    )


def live_library(context: AppContext) -> LibraryBackend:
    """Open the live library, which closes with the context's resources."""
    return context.resources.enter_context(
        closing(beets_runtime(context).open_library())
    )


def scratch_library(
    context: AppContext, runtime: BeetsRuntime, scratch_dir: Path, sources: Sources
) -> tuple[OpenLibrary, Matcher]:
    """Copy the live library into ``scratch_dir`` and open the copy.

    The caller closes the copy before it deletes ``scratch_dir``.
    """
    live = runtime.library_path
    size = live.stat().st_size if live.is_file() else 0
    progress = context.progress()
    progress.begin(COPYING, 1, size)
    progress.started(live)
    try:
        groups = GroupLookup(
            BeetsReleaseGroups(), context.settings.lookup.group_release_limit
        )
        library, matcher = runtime.open_scratch(scratch_dir, sources, groups)
        progress.flushed(size)
        progress.finished(live)
    finally:
        progress.end()
    return library, matcher


def result_stores(context: AppContext) -> dict[Store, ResultStore]:
    """Return the caches of the check results and of the lookup results."""
    dirs = context.dirs
    return {
        Store.CHECKS: ResultStore(dirs.check_results),
        Store.LOOKUPS: ResultStore(dirs.lookup_results),
    }


def album_services(context: AppContext, library: LibraryBackend) -> AlbumServices:
    stores = result_stores(context).values()

    def forget(folder: Path) -> None:
        for store in stores:
            store.remove(folder)

    return AlbumServices(
        library=library,
        forget=forget,
        folders=folder_rules(context),
        replaced=replaced_directory(context),
        measurements=context.cache,
        notify=context.warn,
        emit=context.emit,
        detail=context.emit_verbose,
    )


def replaced_directory(context: AppContext) -> Path:
    """Return the run's folder in ``paths.replaced``, named by its start time."""
    stamp = context.started.strftime(RUN_STAMP)
    return context.settings.paths.replaced / stamp


def folder_rules(context: AppContext) -> FolderRules:
    settings = context.settings
    return FolderRules(
        mime_type=mime_type_reader(context.runner, context.search_path),
        image_types=settings.import_.image_types,
        audio_extensions=settings.check.audio_extensions,
    )


@contextmanager
def mutating(
    context: AppContext, library: Callable[[], LibraryBackend], *, dry_run: bool
) -> Generator[None]:
    """Hold the mutation lock, after settling interrupted imports, unless ``dry_run``.

    A dry run changes nothing, so it takes no lock. ``library`` is opened only when
    an interrupted import needs it. The albums that settling completed are shared
    as their import would have shared them.
    """
    if dry_run:
        yield
        return
    with Flock(context.dirs.lock_file, shared=False):
        journals = album_journals(context.dirs.journals)
        if pending := journals.pending():
            context.notify(render.settling(len(pending)))
            services = album_services(context, library())
            recovered = AlbumRecovery(journals, services).recover_all()
            _ = share_imported(context, services.library, _completed(recovered))
        yield


def _completed(recovered: Sequence[RecoveredAlbum]) -> RunScope:
    """Return the scope of the albums that settling completed, as one import."""
    return RunScope(()).imported(
        (album.album for album in recovered if album.album is not None),
        (album.replaced for album in recovered if album.replaced is not None),
    )
