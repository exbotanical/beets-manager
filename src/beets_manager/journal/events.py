from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field

from beets_manager.config.model import FrozenModel
from beets_manager.importing.plan import ManifestEntry
from beets_manager.library.backend import (
    AlbumAdded,
    AlbumImported,
    ArtSet,
    ItemCopied,
    ItemWritten,
)


class Begin(FrozenModel):
    kind: Literal["begin"] = "begin"
    plan_id: str
    release_id: str
    folder: Path
    manifest: tuple[ManifestEntry, ...]
    replacing: int | None


class Snapshot(FrozenModel):
    """The files of the download folder before beets reads it."""

    kind: Literal["snapshot"] = "snapshot"
    files: tuple[Path, ...]


class Committed(FrozenModel):
    """The album matches its plan; from here on, recovery completes the album."""

    kind: Literal["commit"] = "commit"
    album_id: int


type JournalEvent = Annotated[
    Begin
    | Snapshot
    | AlbumAdded
    | ItemCopied
    | ItemWritten
    | ArtSet
    | AlbumImported
    | Committed,
    Field(discriminator="kind"),
]
