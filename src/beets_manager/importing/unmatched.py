from pathlib import Path
from typing import Literal

from music_manager_runtime.config import FrozenModel
from music_manager_runtime.fs import atomic_write
from pydantic import AwareDatetime, ValidationError

from beets_manager.errors import UnmatchedRecordError
from beets_manager.importing.plan import folder_file
from beets_manager.library.backend import Candidate

SCHEMA_VERSION = 1


class UnmatchedFolder(FrozenModel):
    """A folder that import matched to no fitting release, for import --identify."""

    schema_version: Literal[1] = SCHEMA_VERSION
    folder: Path
    reason: str
    best: Candidate | None
    recorded: AwareDatetime


class UnmatchedStore:
    """One JSON record per unmatched folder, named as ``PlanStore`` names plans."""

    def __init__(self, directory: Path) -> None:
        self.directory: Path = directory

    def path(self, folder: Path) -> Path:
        return folder_file(self.directory, folder)

    def save(self, record: UnmatchedFolder) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        data = record.model_dump_json(indent=2).encode()
        atomic_write(self.path(record.folder), data)

    def load(self, folder: Path) -> UnmatchedFolder:
        return self.load_file(self.path(folder))

    def remove(self, folder: Path) -> None:
        self.path(folder).unlink(missing_ok=True)

    def folders(self) -> list[Path]:
        """Return the folder of every record, sorted."""
        if not self.directory.is_dir():
            return []
        return sorted(
            self.load_file(path).folder for path in self.directory.glob("*.json")
        )

    def load_file(self, path: Path) -> UnmatchedFolder:
        try:
            return UnmatchedFolder.model_validate_json(path.read_bytes())
        except ValidationError:
            message = f"the record {path} is not valid; run beets-manager import again"
            raise UnmatchedRecordError(message) from None
