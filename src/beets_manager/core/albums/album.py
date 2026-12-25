import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Self

from music_manager_runtime.config import FrozenModel
from music_manager_runtime.fs import sha256_file

from beets_manager.common.stored_paths import StoredPath

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping
    from pathlib import Path

    from music_manager_runtime.scan import ScannedFile

    from beets_manager.core.checks.overrides import Justified
    from beets_manager.core.library.backend import Candidate, FieldValue, PlannedFile


class ManifestEntry(FrozenModel):
    path: StoredPath
    sha256: str
    size: int

    @classmethod
    def of(cls, folder: Path, scanned: ScannedFile) -> Self:
        return cls(
            path=scanned.path.relative_to(folder),
            sha256=sha256_file(scanned.path).hex(),
            size=scanned.stamp.size,
        )


class Proposed(FrozenModel):
    """A proposed field value and the source it came from, as the user reads it."""

    value: str
    source: str


class Replacement(FrozenModel):
    album_id: int
    folder: StoredPath


@dataclass(frozen=True, slots=True)
class AlbumImport:
    """What the import does with the folder of one release whose plan is accepted.

    ``manifest`` records each file's SHA-256 when the import began,
    ``denied_genres`` the genres that the vocabulary kept out of ``genres``, and
    ``overrides`` each check failure that --skip-check accepted, by the file's path
    in ``folder``. ``source_fields`` are the fields that the source of the release
    sets. ``sided`` is whether every release of its release group has sides.
    """

    import_id: str
    folder: Path
    release_id: str
    match: Candidate
    manifest: tuple[ManifestEntry, ...]
    files: tuple[PlannedFile, ...]
    # None when no source proposes a category.
    category: Proposed | None
    genres: tuple[Proposed, ...]
    missing: int
    missing_note: str
    sided: bool = False
    replacement: Replacement | None = None
    denied_genres: tuple[str, ...] = ()
    overrides: tuple[Justified, ...] = ()
    source_fields: Mapping[str, FieldValue] = field(
        default_factory=dict[str, "FieldValue"]
    )

    @property
    def destination(self) -> Path:
        return self.files[0].destination.parent

    @property
    def tracks(self) -> int:
        return len(self.files)


def manifest(folder: Path, files: Iterable[ScannedFile]) -> tuple[ManifestEntry, ...]:
    """Hash each of ``files``, sorted by path, as the manifest of ``folder``."""
    return tuple(
        sorted(
            (ManifestEntry.of(folder, scanned) for scanned in files),
            key=lambda entry: os.fsencode(entry.path),
        )
    )
