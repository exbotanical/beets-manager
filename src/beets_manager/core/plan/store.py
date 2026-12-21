import hashlib
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING, ClassVar, Literal

from music_manager_runtime.config import FrozenModel
from music_manager_runtime.fs import atomic_write
from pydantic import BaseModel, ConfigDict, JsonValue, ValidationError

from beets_manager.common.stored_paths import StoredPath

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

SCHEMA_VERSION = 1


class Entry(FrozenModel):
    """A cached result and the key it was computed under.

    ``manifest`` is the release's fingerprint, and ``inputs`` the fingerprint of the
    results of the component's dependencies.
    """

    version: str
    manifest: str
    inputs: str
    result: dict[str, JsonValue]


class _Header(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="ignore")
    schema_version: int


class _Document(FrozenModel):
    schema_version: Literal[1] = SCHEMA_VERSION
    release: StoredPath
    results: dict[str, Entry]


@dataclass(frozen=True, slots=True)
class Damaged:
    """A cache file that cannot be read; only its own release is affected."""

    file: Path


def path_key(path: Path) -> str:
    """Return the SHA-256 of ``path``'s bytes, by which the store names its file."""
    return hashlib.sha256(os.fsencode(path)).hexdigest()


class ResultStore:
    """One JSON file of component results per release, named by its path's SHA-256.

    Reading one release reads only that release's file. A file of another schema
    version reads as empty, and is replaced on the next save.
    """

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    def path(self, release: Path) -> Path:
        return self.directory / f"{path_key(release)}.json"

    def load(self, release: Path) -> dict[str, Entry] | Damaged:
        file = self.path(release)
        try:
            data = file.read_bytes()
        except FileNotFoundError:
            return {}
        try:
            if _Header.model_validate_json(data).schema_version != SCHEMA_VERSION:
                return {}
            document = _Document.model_validate_json(data)
        except ValidationError:
            return Damaged(file)
        if document.release != release:
            return Damaged(file)
        return dict(document.results)

    def save(self, release: Path, entries: Mapping[str, Entry]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        document = _Document(release=release, results=dict(entries))
        atomic_write(self.path(release), document.model_dump_json(indent=2).encode())

    def remove(self, release: Path) -> None:
        self.path(release).unlink(missing_ok=True)
