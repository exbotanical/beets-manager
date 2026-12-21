import os
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.actions.share.links import remove_emptied_folders, under_any
from beets_manager.common.errors import ShareError

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterator, Mapping

    from music_manager_runtime.actions import Action

    from beets_manager.actions.share.record import LinkRecord


def device_of(path: Path) -> int:
    return path.stat().st_dev


@dataclass(frozen=True, slots=True)
class CreateHardlink:
    """Records the link, then creates it, so the record lists every link made."""

    root: Path
    name: Path
    file: Path
    record: LinkRecord

    def describe(self) -> str:
        return f"+ {self.name}"

    def perform(self) -> None:
        link = self.root / self.name
        link.parent.mkdir(parents=True, exist_ok=True)
        self.record.put(self.name, self.file.stat().st_ino)
        link.hardlink_to(self.file)


@dataclass(frozen=True, slots=True)
class RemoveHardlink:
    """Removes the link, then its entry, so the record lists every link left."""

    root: Path
    name: Path
    record: LinkRecord

    def describe(self) -> str:
        return f"- {self.name}"

    def perform(self) -> None:
        link = self.root / self.name
        link.unlink()
        self.record.forget(self.name)
        remove_emptied_folders(self.root, link)


@dataclass(frozen=True, slots=True)
class ForgetLink:
    """Removes the entry of a recorded link that no longer exists."""

    name: Path
    record: LinkRecord

    def describe(self) -> str:
        return f"- {self.name} (already gone)"

    def perform(self) -> None:
        self.record.forget(self.name)


@dataclass(frozen=True, slots=True)
class HardlinkTree:
    """Folders that mirror each album's, with a hard link to each regular file.

    A file in the root is managed when ``record`` lists it with its current inode
    and it is a regular file on the library's file system; the tree changes no
    other file. An inode number identifies a file only within one file system, so
    each sync compares the devices of the library and of each listed file, and the
    record stores no device.
    """

    root: Path
    library: Path
    record: LinkRecord
    device: Callable[[Path], int] = device_of

    def unshared(self, wanted: Mapping[Path, Path]) -> tuple[Path, ...]:
        self._require_one_file_system()
        managed = self._managed()
        return tuple(
            album
            for name, album in sorted(wanted.items())
            if any(
                managed.get(link) != file.stat().st_ino
                for link, file in _album_files(name, album)
            )
        )

    def reconcile(
        self, wanted: Mapping[Path, Path], kept: Collection[Path] = ()
    ) -> list[Action]:
        self._require_one_file_system()
        return self._changes(
            _wanted_files(wanted), lambda link: not under_any(link, kept)
        )

    def link(
        self, wanted: Mapping[Path, Path], retired: Collection[Path] = ()
    ) -> list[Action]:
        self._require_one_file_system()
        files = _wanted_files(wanted)
        return self._changes(
            files, lambda link: link in files or under_any(link, retired)
        )

    def _changes(
        self, files: Mapping[Path, Path], removable: Callable[[Path], bool]
    ) -> list[Action]:
        """Return the actions that link ``files`` and remove each ``removable`` link.

        A ``removable`` link goes unless it is the link of one of ``files``.
        """
        managed = self._managed()
        self._refuse_blocked(files, managed)
        current = {link: file.stat().st_ino for link, file in files.items()}
        # A link whose library file has a new inode is removed, then added.
        removals: list[Action] = [
            RemoveHardlink(self.root, link, self.record)
            for link, inode in sorted(managed.items())
            if current.get(link) != inode and removable(link)
        ]
        forgotten: list[Action] = [
            ForgetLink(link, self.record)
            for link in sorted(self.record.links())
            if link not in files
            and removable(link)
            and _status(self.root / link) is None
        ]
        additions = self._additions(files, managed, current)
        return [*removals, *forgotten, *additions]

    def _refuse_blocked(
        self, files: Mapping[Path, Path], managed: Mapping[Path, int]
    ) -> None:
        if blocked := sorted(
            link
            for link in files
            if link not in managed and _status(self.root / link) is not None
        ):
            message = f"not a managed link, so left as it is: {self.root / blocked[0]}"
            raise ShareError(message)

    def _additions(
        self,
        files: Mapping[Path, Path],
        managed: Mapping[Path, int],
        current: Mapping[Path, int],
    ) -> list[Action]:
        return [
            CreateHardlink(self.root, link, file, self.record)
            for link, file in sorted(files.items())
            if managed.get(link) != current[link]
        ]

    def _managed(self) -> dict[Path, int]:
        device = self.device(self.library)
        return {
            link: inode
            for link, inode in self.record.links().items()
            if self._is_link(self.root / link, inode, device)
        }

    def _is_link(self, path: Path, inode: int, device: int) -> bool:
        """Return whether ``path`` is the regular file ``inode`` on ``device``."""
        status = _status(path)
        return (
            status is not None
            and stat.S_ISREG(status.st_mode)
            and status.st_ino == inode
            and self.device(path) == device
        )

    def _require_one_file_system(self) -> None:
        existing = self.root
        while not existing.exists():
            existing = existing.parent
        if self.device(existing) != self.device(self.library):
            message = (
                f"{self.root} and the library {self.library} are on different"
                " file systems, and a hard link cannot join them"
            )
            raise ShareError(message)


def _wanted_files(wanted: Mapping[Path, Path]) -> dict[Path, Path]:
    """Map the path in the root of each file of the albums of ``wanted`` to it."""
    return {
        link: file
        for name, album in sorted(wanted.items())
        for link, file in _album_files(name, album)
    }


def _album_files(name: Path, album: Path) -> Iterator[tuple[Path, Path]]:
    """Yield the path in the root and the library path of each file of ``album``."""
    for folder, _, filenames in os.walk(album):
        for filename in filenames:
            file = Path(folder, filename)
            if file.is_file() and not file.is_symlink():
                yield name / file.relative_to(album), file


def _status(path: Path) -> os.stat_result | None:
    """Return the status of ``path`` itself, or None when it is absent."""
    try:
        return path.lstat()
    except FileNotFoundError:
        return None
