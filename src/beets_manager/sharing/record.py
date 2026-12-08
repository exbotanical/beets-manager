from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.config import FrozenModel, describe_invalid
from music_manager_runtime.fs import atomic_write
from pydantic import ValidationError

from beets_manager.errors import ShareError

if TYPE_CHECKING:
    import os
    from collections.abc import Mapping

# The device and inode of a file.
type FileId = tuple[int, int]


def file_id(status: os.stat_result) -> FileId:
    return status.st_dev, status.st_ino


class _Document(FrozenModel):
    links: dict[str, FileId]


class LinkRecord:
    """The links that a hardlink tree created: each path in its root, and its file.

    Each change rewrites the file in one step.
    """

    def __init__(self, path: Path) -> None:
        self.path: Path = path
        self._links: dict[Path, FileId] | None = None

    def links(self) -> Mapping[Path, FileId]:
        return dict(self._loaded())

    def put(self, name: Path, identity: FileId) -> None:
        links = self._loaded()
        links[name] = identity
        self._save(links)

    def forget(self, name: Path) -> None:
        links = self._loaded()
        _ = links.pop(name, None)
        self._save(links)

    def _loaded(self) -> dict[Path, FileId]:
        if self._links is None:
            self._links = self._read()
        return self._links

    def _read(self) -> dict[Path, FileId]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        try:
            document = _Document.model_validate_json(text)
        except ValidationError as error:
            raise ShareError(describe_invalid(str(self.path), error)) from None
        return {Path(name): identity for name, identity in document.links.items()}

    def _save(self, links: Mapping[Path, FileId]) -> None:
        document = _Document(
            links={str(name): identity for name, identity in sorted(links.items())}
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, document.model_dump_json().encode())
