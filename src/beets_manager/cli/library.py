from contextlib import contextmanager
from typing import TYPE_CHECKING

from beets_manager.adapter.beets.runtime import BeetsRuntime
from beets_manager.importing.plan import PlanStore
from beets_manager.importing.transaction import AlbumServices
from beets_manager.journal.journal import JournalStore
from beets_manager.journal.recovery import Recovery
from beets_manager.runtime.lock import MutationLock

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path

    from beets_manager.cli.context import AppContext
    from beets_manager.library.backend import LibraryBackend, Matcher

COPYING = "copying the beets library"


def live_library(context: AppContext) -> LibraryBackend:
    runtime = BeetsRuntime.start(context.settings.beets, context.redactor)
    return runtime.open_library()


def scratch_library(
    context: AppContext, scratch_dir: Path
) -> tuple[LibraryBackend, Matcher]:
    """Copy the live library into ``scratch_dir`` and open the copy."""
    runtime = BeetsRuntime.start(context.settings.beets, context.redactor)
    live = runtime.library_path
    size = live.stat().st_size if live.is_file() else 0
    progress = context.progress()
    progress.begin(COPYING, 1, size)
    progress.started(live)
    try:
        library, matcher = runtime.open_scratch(scratch_dir)
        progress.advanced(live, size)
    finally:
        progress.end()
    return library, matcher


def album_services(context: AppContext, library: LibraryBackend) -> AlbumServices:
    return AlbumServices(
        library=library,
        plans=PlanStore(context.dirs.plans),
        archive_subfolder=context.settings.paths.archive_subfolder,
        notify=context.notify,
    )


@contextmanager
def mutating(
    context: AppContext, library: LibraryBackend, *, dry_run: bool
) -> Generator[None]:
    """Hold the mutation lock, after settling interrupted imports, unless ``dry_run``.

    A dry run changes nothing, so it takes no lock.
    """
    if dry_run:
        yield
        return
    with MutationLock(context.dirs.lock_file):
        journals = JournalStore(context.dirs.journals)
        _ = Recovery(journals, album_services(context, library)).recover_all()
        yield
