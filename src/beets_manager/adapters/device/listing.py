import os
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

# The entries of a Syncthing folder's root that belong to Syncthing or to the
# device, which neither listing reports and the mirror never changes.
RESERVED_NAMES = frozenset({".stfolder", ".stignore", ".thumbnails"})
# toybox find on the device prints each file as its size, its modification time in
# seconds, and its path below the root, ended by a NUL.
FIND_FORMAT = r"%s\t%T@\t%P\0"


@dataclass(frozen=True, slots=True)
class FileState:
    size: int
    # Seconds since the epoch.
    modified: float


@dataclass(frozen=True, slots=True)
class Listing:
    """The files and folders below a root, by their path relative to it."""

    files: Mapping[PurePosixPath, FileState]
    folders: frozenset[PurePosixPath]


def is_reserved(name: PurePosixPath) -> bool:
    return bool(name.parts) and name.parts[0] in RESERVED_NAMES


def local_listing(root: Path) -> Listing:
    """Return the files and folders below ``root``, without the reserved entries."""
    files: dict[PurePosixPath, FileState] = {}
    folders: set[PurePosixPath] = set()
    for directory, subdirectories, names in os.walk(root):
        base = PurePosixPath(Path(directory).relative_to(root).as_posix())
        subdirectories[:] = [
            sub for sub in subdirectories if not is_reserved(base / sub)
        ]
        folders.update(base / sub for sub in subdirectories)
        for name in names:
            relative = base / name
            if is_reserved(relative):
                continue
            status = (Path(directory) / name).stat()
            files[relative] = FileState(status.st_size, status.st_mtime)
    return Listing(files, frozenset(folders))


def parse_files(output: bytes) -> dict[PurePosixPath, FileState]:
    """Return the files of FIND_FORMAT output, without the reserved entries."""
    files: dict[PurePosixPath, FileState] = {}
    for record in output.split(b"\0"):
        if not record:
            continue
        size, modified, name = record.decode().split("\t", 2)
        relative = PurePosixPath(name)
        if not is_reserved(relative):
            files[relative] = FileState(int(size), float(modified))
    return files


def parse_folders(output: bytes) -> frozenset[PurePosixPath]:
    """Return the folders of NUL-ended relative paths, without the reserved ones."""
    names = (PurePosixPath(record.decode()) for record in output.split(b"\0"))
    return frozenset(name for name in names if name.parts and not is_reserved(name))
