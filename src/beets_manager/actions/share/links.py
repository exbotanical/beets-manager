from typing import TYPE_CHECKING, Protocol

from beets_manager.common.errors import ShareError

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping
    from pathlib import Path

    from music_manager_runtime.actions import Action


def in_library(album: Path, library: Path) -> bool:
    """Return whether ``album`` is a folder below the library directory."""
    return album.is_relative_to(library) and album != library


def link_name(album: Path, library: Path) -> Path:
    """Return the album's path in the library."""
    if not in_library(album, library):
        message = f"album outside the library: {album}"
        raise ShareError(message)
    return album.relative_to(library)


def under_any(link: Path, names: Collection[Path]) -> bool:
    """Return whether ``link`` is one of ``names`` or lies below one of them."""
    return any(link.is_relative_to(name) for name in names)


def remove_emptied_folders(root: Path, link: Path) -> None:
    """Remove each folder above ``link``, up to ``root``, that holds nothing."""
    # The share mirrors the library's folders, so a folder that held only removed
    # links goes.
    folder = link.parent
    while folder != root and not any(folder.iterdir()):
        folder.rmdir()
        folder = folder.parent


class LinkTree(Protocol):
    """A share root that mirrors album folders of the library.

    ``wanted`` maps the path of each album in the library to its album folder.
    """

    def unshared(self, wanted: Mapping[Path, Path]) -> tuple[Path, ...]:
        """Return the album folders of ``wanted`` that the root does not share."""
        ...

    def reconcile(
        self, wanted: Mapping[Path, Path], kept: Collection[Path] = ()
    ) -> list[Action]:
        """Return the actions that make the root share ``wanted`` and nothing else.

        The links under each name of ``kept`` stay as they are.
        """
        ...

    def link(
        self, wanted: Mapping[Path, Path], retired: Collection[Path] = ()
    ) -> list[Action]:
        """Return the actions that make the root share each album of ``wanted``.

        Each link under a name of ``retired`` that ``wanted`` does not name is
        removed. No link outside the albums of ``wanted`` and ``retired`` changes.
        """
        ...
