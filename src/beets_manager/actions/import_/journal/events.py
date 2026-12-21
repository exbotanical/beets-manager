from typing import Annotated, Literal

from music_manager_runtime.config import FrozenModel
from pydantic import Field

from beets_manager.common.stored_paths import StoredPath
from beets_manager.core.albums.album import ManifestEntry, Replacement
from beets_manager.core.checks.overrides import Justified
from beets_manager.core.library.backend import (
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
    folder: StoredPath
    manifest: tuple[ManifestEntry, ...]
    replacement: Replacement | None
    # The check failures that the album's record names once it is imported.
    overrides: tuple[Justified, ...]


class ImageRenamed(FrozenModel):
    """An image of the download folder is about to get its content's extension."""

    kind: Literal["image_renamed"] = "image_renamed"
    source: StoredPath
    destination: StoredPath


class Snapshot(FrozenModel):
    """The files of the download folder before beets reads it."""

    kind: Literal["snapshot"] = "snapshot"
    files: tuple[StoredPath, ...]


class StripStarted(FrozenModel):
    """A copy of an item's file without the tags outside its FLAC stream is next.

    ``temporary`` is the path of the copy, in the folder of the file.
    """

    kind: Literal["strip_started"] = "strip_started"
    item_id: int
    temporary: StoredPath


class StripReplaced(FrozenModel):
    """The copy without the tags outside its FLAC stream replaced the item's file."""

    kind: Literal["strip_replaced"] = "strip_replaced"
    item_id: int


class Committed(FrozenModel):
    """The album matches its plan; from here on, recovery completes the album."""

    kind: Literal["commit"] = "commit"
    album_id: int


type ReplaceStepName = Literal[
    "old_removed", "old_kept", "old_moving", "old_copied", "old_moved"
]


class ReplaceStep(FrozenModel):
    """A step of retiring the replaced album, written once the step is done.

    ``old_moving`` is written before the move, with the folder it moves to.
    """

    kind: Literal["replace"] = "replace"
    step: ReplaceStepName
    destination: StoredPath | None = None


type LeftoverStepName = Literal["source_deleted", "image_moving", "folder_removed"]


class LeftoverStep(FrozenModel):
    """A change to the download folder after the import, written once it is done.

    ``image_moving`` is written before the move, with the path the image moves to.
    """

    kind: Literal["leftover"] = "leftover"
    step: LeftoverStepName
    path: StoredPath
    destination: StoredPath | None = None


type JournalEvent = Annotated[
    Begin
    | ImageRenamed
    | Snapshot
    | AlbumAdded
    | ItemCopied
    | StripStarted
    | StripReplaced
    | ItemWritten
    | ArtSet
    | AlbumImported
    | Committed
    | ReplaceStep
    | LeftoverStep,
    Field(discriminator="kind"),
]
