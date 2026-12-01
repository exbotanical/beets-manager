from contextlib import contextmanager
from typing import TYPE_CHECKING

from music_manager_runtime.lock import Flock

from beets_manager.adapter.beets.compatibility import BeetsGuard
from beets_manager.adapter.beets.runtime import NO_OVERLAY, BeetsRuntime
from beets_manager.importing.mime import mime_type_reader
from beets_manager.importing.phase import AlbumServices, FolderRules
from beets_manager.importing.plan import PlanStore
from beets_manager.journal.journal import album_journals
from beets_manager.journal.recovery import AlbumRecovery

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator, Mapping
    from pathlib import Path

    from beets_manager.adapter.beets.views import OverlayValue
    from beets_manager.cli.context import AppContext
    from beets_manager.library.backend import LibraryBackend, Matcher

COPYING = "copying the beets library"
RUN_STAMP = "%Y%m%dT%H%M%S"


def beets_runtime(
    context: AppContext,
    overlay: Mapping[str, OverlayValue] = NO_OVERLAY,
    disabled: Collection[str] = (),
) -> BeetsRuntime:
    guard = BeetsGuard(context.runner, context.search_path, context.warn)
    beets = context.settings.beets
    return BeetsRuntime.start(beets, context.redactor, guard, overlay, disabled)


def live_library(context: AppContext) -> LibraryBackend:
    return beets_runtime(context).open_library()


def scratch_library(
    context: AppContext,
    scratch_dir: Path,
    overlay: Mapping[str, OverlayValue] = NO_OVERLAY,
    disabled: Collection[str] = (),
) -> tuple[LibraryBackend, Matcher]:
    """Copy the live library into ``scratch_dir`` and open the copy."""
    runtime = beets_runtime(context, overlay, disabled)
    live = runtime.library_path
    size = live.stat().st_size if live.is_file() else 0
    progress = context.progress()
    progress.begin(COPYING, 1, size)
    progress.started(live)
    try:
        library, matcher = runtime.open_scratch(scratch_dir)
        progress.flushed(size)
        progress.finished(live)
    finally:
        progress.end()
    return library, matcher


def album_services(context: AppContext, library: LibraryBackend) -> AlbumServices:
    settings = context.settings
    return AlbumServices(
        library=library,
        plans=PlanStore(context.dirs.plans),
        archive_subfolder=settings.paths.archive_subfolder,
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
    an interrupted import needs it.
    """
    if dry_run:
        yield
        return
    with Flock(context.dirs.lock_file, shared=False):
        journals = album_journals(context.dirs.journals)
        if journals.pending():
            services = album_services(context, library())
            _ = AlbumRecovery(journals, services).recover_all()
        yield
