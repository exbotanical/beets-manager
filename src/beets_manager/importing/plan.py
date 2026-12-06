import hashlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Self

from music_manager_runtime.config import FrozenModel
from music_manager_runtime.fs import atomic_write, sha256_file
from pydantic import ValidationError

from beets_manager.checks.analyzers import FileSubject
from beets_manager.errors import PlanError
from beets_manager.library.backend import Candidate, PlannedFile

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from music_manager_runtime.scan import ScannedFile

SCHEMA_VERSION = 3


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


class Proposed(FrozenModel):
    """A proposed field value and the source it came from, as the user reads it."""

    value: str
    source: str


class Replacement(FrozenModel):
    album_id: int
    folder: Path


class ImportPlan(FrozenModel):
    """What ``import --apply`` does with one folder, decided when it was proposed."""

    schema_version: Literal[3] = SCHEMA_VERSION
    plan_id: str
    folder: Path
    release_id: str
    match: Candidate
    manifest: tuple[ManifestEntry, ...]
    tracks: int
    destination: Path
    files: tuple[PlannedFile, ...]
    category: Proposed
    genres: tuple[Proposed, ...]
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


def files_in(folder: Path, files: Iterable[ScannedFile]) -> list[ScannedFile]:
    return [scanned for scanned in files if scanned.path.is_relative_to(folder)]


def folder_manifest(
    folder: Path, files: Iterable[ScannedFile], hashed: Mapping[Path, FileSubject]
) -> tuple[ManifestEntry, ...]:
    """Return the manifest of ``folder``, hashing the files the checks skipped."""
    subjects = (
        hashed.get(f.path) or FileSubject(f.path, sha256_file(f.path), f.stamp)
        for f in files_in(folder, files)
    )
    return manifest(folder, subjects)


def folder_file(directory: Path, folder: Path) -> Path:
    """Return the JSON file of ``folder``, named by the SHA-256 of its path."""
    name = hashlib.sha256(os.fsencode(folder)).hexdigest()
    return directory / f"{name}.json"


class PlanStore:
    """One JSON plan per folder, named by the SHA-256 of the folder's path."""

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    def path(self, folder: Path) -> Path:
        return folder_file(self.directory, folder)

    def save(self, plan: ImportPlan) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path(plan.folder), plan.model_dump_json(indent=2).encode())

    def load(self, folder: Path) -> ImportPlan:
        path = self.path(folder)
        if not path.is_file():
            message = f"no plan for {folder}; run beets-manager import on it first"
            raise PlanError(message)
        return self.load_file(path)

    def remove(self, folder: Path) -> None:
        self.path(folder).unlink(missing_ok=True)

    def folders(self) -> list[Path]:
        """Return the folder of every saved plan, sorted."""
        if not self.directory.is_dir():
            return []
        return sorted(
            self.load_file(path).folder for path in self.directory.glob("*.json")
        )

    def load_file(self, path: Path) -> ImportPlan:
        try:
            return ImportPlan.model_validate_json(path.read_bytes())
        except ValidationError:
            message = f"the plan {path} is not valid; run beets-manager import again"
            raise PlanError(message) from None
