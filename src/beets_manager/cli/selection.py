from typing import TYPE_CHECKING, Protocol

from beets_manager.cli import render
from beets_manager.importing.selection import select_saved

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.cli.context import AppContext


class SavedFolders(Protocol):
    def folders(self) -> list[Path]: ...

    def remove(self, folder: Path) -> None: ...


def select_folders(
    ctx: AppContext,
    paths: Sequence[Path],
    store: SavedFolders,
    noun: str,
    *,
    dry_run: bool,
) -> tuple[Path, ...]:
    """Return the folders of ``store`` that ``paths`` select, as ``select_saved`` does.

    The stale files are removed and listed, and each PATH that selects no folder is
    named; ``noun`` names a saved file.
    """
    selection = select_saved(paths, ctx.settings.paths, store.folders())
    remove_stale(ctx, store, selection.stale, noun, dry_run=dry_run)
    for path in selection.unselected:
        ctx.notify(render.unselected_path(path, noun))
    return selection.folders


def remove_stale(
    ctx: AppContext,
    store: SavedFolders,
    stale: Sequence[Path],
    noun: str,
    *,
    dry_run: bool,
) -> None:
    """Remove the saved file of each folder in ``stale``; a dry run only lists them."""
    if not dry_run:
        for folder in stale:
            store.remove(folder)
    if not stale or ctx.quiet:
        return
    ctx.notify(render.stale_saved(noun, dry_run=dry_run))
    for folder in stale:
        ctx.notify_detail(f"  {folder}")
