from pathlib import Path
from typing import TYPE_CHECKING

from music_manager_runtime.config import FrozenModel, describe_invalid
from music_manager_runtime.fs import atomic_write
from pydantic import ValidationError

from beets_manager.common.errors import ShareError

if TYPE_CHECKING:
    from collections.abc import Mapping


class _Document(FrozenModel):
    links: dict[str, int]


class LinkRecord:
    """The links that a hardlink tree created: each path in its root, and its inode.

    Each change rewrites the file in one step.
    """

    def __init__(self, path: Path) -> None:
        self.path: Path = path
        self._links: dict[Path, int] | None = None

    def links(self) -> Mapping[Path, int]:
        return dict(self._loaded())

    def put(self, name: Path, inode: int) -> None:
        links = self._loaded()
        links[name] = inode
        self._save(links)

    def forget(self, name: Path) -> None:
        links = self._loaded()
        _ = links.pop(name, None)
        self._save(links)

    def _loaded(self) -> dict[Path, int]:
        if self._links is None:
            self._links = self._read()
        return self._links

    def _read(self) -> dict[Path, int]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return {}
        try:
            document = _Document.model_validate_json(text)
        except ValidationError as error:
            raise ShareError(describe_invalid(str(self.path), error)) from None
        return {Path(name): inode for name, inode in document.links.items()}

    def _save(self, links: Mapping[Path, int]) -> None:
        document = _Document(
            links={str(name): inode for name, inode in sorted(links.items())}
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, document.model_dump_json().encode())
