import hashlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Self

from pydantic import ValidationError

from beets_manager.config.model import FrozenModel
from beets_manager.library.backend import PlannedFile
from beets_manager.runtime.errors import PlanError
from beets_manager.runtime.fs import atomic_write

if TYPE_CHECKING:
    from collections.abc import Iterable

    from beets_manager.checks.analyzers import FileSubject

SCHEMA_VERSION = 1


class ManifestEntry(FrozenModel):
    path: Path
    sha256: str
    size: int

    @classmethod
    def of(cls, folder: Path, subject: FileSubject) -> Self:
        return cls(
            path=subject.path.relative_to(folder),
            sha256=subject.digest.hex(),
            size=subject.size,
        )


class Replacement(FrozenModel):
    album_id: int
    folder: Path


class ImportPlan(FrozenModel):
    """What ``import --apply`` does with one folder, decided when it was proposed."""

    schema_version: Literal[1] = SCHEMA_VERSION
    plan_id: str
    folder: Path
    release_id: str
    manifest: tuple[ManifestEntry, ...]
    tracks: int
    destination: Path
    files: tuple[PlannedFile, ...]
    category: str
    genres: tuple[str, ...]
    missing: int
    missing_note: str
    replacement: Replacement | None = None


def manifest(
    folder: Path, subjects: Iterable[FileSubject]
) -> tuple[ManifestEntry, ...]:
    return tuple(
        sorted(
            (ManifestEntry.of(folder, subject) for subject in subjects),
            key=lambda entry: os.fsencode(entry.path),
        )
    )


class PlanStore:
    """One JSON plan per folder, named by the SHA-256 of the folder's path."""

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    def path(self, folder: Path) -> Path:
        name = hashlib.sha256(os.fsencode(folder)).hexdigest()
        return self.directory / f"{name}.json"

    def save(self, plan: ImportPlan) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path(plan.folder), plan.model_dump_json(indent=2).encode())

    def load(self, folder: Path) -> ImportPlan:
        try:
            text = self.path(folder).read_bytes()
        except FileNotFoundError:
            message = f"no plan for {folder}; run beets-manager import on it first"
            raise PlanError(message) from None
        try:
            return ImportPlan.model_validate_json(text)
        except ValidationError:
            message = (
                f"the plan for {folder} is not valid;"
                " run beets-manager import on it again"
            )
            raise PlanError(message) from None

    def remove(self, folder: Path) -> None:
        self.path(folder).unlink(missing_ok=True)
