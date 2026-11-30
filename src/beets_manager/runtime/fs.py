import hashlib
import os
import tempfile
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, NewType, Self

from beets_manager.config.model import GLOB_CHARACTERS
from beets_manager.runtime.errors import UsageError

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

Digest = NewType("Digest", bytes)


def file_extension(path: Path) -> str:
    # As in soulseek_check: the text after the last dot of a name that contains
    # one, so that ".hidden" has the extension "hidden".
    name = path.name
    return name.rpartition(".")[2].lower() if "." in name else ""


def sha256_file(path: Path) -> Digest:
    with path.open("rb") as handle:
        return Digest(hashlib.file_digest(handle, "sha256").digest())


@dataclass(frozen=True, slots=True)
class FileStamp:
    size: int
    mtime_ns: int
    inode: int
    device: int

    @classmethod
    def of(cls, path: Path) -> Self:
        status = path.stat()
        return cls(status.st_size, status.st_mtime_ns, status.st_ino, status.st_dev)


def atomic_write(path: Path, data: bytes) -> None:
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            _ = handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        _ = Path(temporary).replace(path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    fsync_directory(path)


def fsync_directory(path: Path) -> None:
    """Make the entry of ``path`` in its directory durable."""
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


class PathPatterns:
    """Matches a plain entry as a path prefix and a glob entry with fnmatchcase."""

    def __init__(self, patterns: Iterable[str]) -> None:
        entries = tuple(patterns)
        self._prefixes: tuple[Path, ...] = tuple(
            Path(entry) for entry in entries if not GLOB_CHARACTERS & set(entry)
        )
        self._globs: tuple[str, ...] = tuple(
            entry for entry in entries if GLOB_CHARACTERS & set(entry)
        )

    def matches(self, path: Path) -> bool:
        return any(path.is_relative_to(prefix) for prefix in self._prefixes) or any(
            fnmatchcase(str(path), glob) for glob in self._globs
        )


@dataclass(frozen=True, slots=True)
class ScannedFile:
    path: Path
    stamp: FileStamp


class FolderScanner:
    def __init__(self, ignore: PathPatterns) -> None:
        self._ignore: PathPatterns = ignore

    def scan(self, roots: Sequence[Path], skip: PathPatterns) -> list[ScannedFile]:
        absolute_roots = [Path(os.path.normpath(root.absolute())) for root in roots]
        if missing := [root for root in absolute_roots if not root.exists()]:
            message = f"no such file or directory: {', '.join(map(str, missing))}"
            raise UsageError(message)
        found: dict[Path, ScannedFile] = {}
        for root in absolute_roots:
            for path in self._walk(root):
                if path not in found and not skip.matches(path):
                    found[path] = ScannedFile(path, FileStamp.of(path))
        return sorted(found.values(), key=lambda scanned: os.fsencode(scanned.path))

    def _walk(self, root: Path) -> Iterable[Path]:
        if self._ignore.matches(root):
            return
        if not root.is_dir():
            if root.is_file():
                yield root
            return
        pending: list[tuple[Path, frozenset[tuple[int, int]]]] = [(root, frozenset())]
        while pending:
            directory, ancestors = pending.pop()
            status = directory.stat()
            identity = (status.st_dev, status.st_ino)
            if identity in ancestors:
                continue
            with os.scandir(directory) as entries:
                children = [directory / entry.name for entry in entries]
            for child in children:
                if self._ignore.matches(child):
                    continue
                if child.is_dir():
                    pending.append((child, ancestors | {identity}))
                elif child.is_file():
                    yield child
