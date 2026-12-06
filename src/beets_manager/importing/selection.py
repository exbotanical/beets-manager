from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.importing.propose import child_folders, resolve_folders

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from beets_manager.config.model import PathSettings


@dataclass(frozen=True, slots=True)
class Selection:
    """The saved folders that a command works on.

    ``unselected`` lists each PATH that selects no saved folder, and ``stale`` each
    saved folder that no longer exists and that the selection covers.
    """

    folders: tuple[Path, ...]
    unselected: tuple[Path, ...]
    stale: tuple[Path, ...]


def select_saved(
    paths: Sequence[Path], settings: PathSettings, saved: Sequence[Path]
) -> Selection:
    """Select the folders of ``saved`` that ``paths`` name.

    Without ``paths``, each folder in paths.downloads that ``saved`` contains is
    selected, and every saved folder that no longer exists is stale. A PATH that
    ``saved`` contains is selected; any other PATH selects each of its direct
    subfolders that ``saved`` contains and paths.ignore does not match, and the
    saved folders directly under it that no longer exist are stale.
    """
    known = set(saved)
    gone = [folder for folder in saved if not folder.exists()]
    if not paths:
        downloads = resolve_folders([], settings)
        selected = tuple(folder for folder in downloads if folder in known)
        return Selection(selected, (), tuple(gone))
    folders: list[Path] = []
    unselected: list[Path] = []
    parents: set[Path] = set()
    for path in resolve_folders(paths, settings):
        if path in known:
            folders.append(path)
            continue
        parents.add(path)
        children = [c for c in child_folders(path, settings.ignore) if c in known]
        folders.extend(children)
        if not children:
            unselected.append(path)
    stale = tuple(folder for folder in gone if folder.parent in parents)
    return Selection(tuple(dict.fromkeys(folders)), tuple(unselected), stale)
