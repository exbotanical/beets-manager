from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.library.records import AlbumRecord


@dataclass(frozen=True, slots=True)
class FieldChange:
    """A library field of an album, as it is and as the tag rules set it."""

    field: str
    before: str
    after: str


@dataclass(frozen=True, slots=True)
class TagChange:
    """A tag of a file, as the file has it and as writing the file leaves it.

    An empty tuple is an absent tag.
    """

    tag: str
    before: tuple[str, ...]
    after: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FileTags:
    """The tag changes of one file, or why the file was not read or written."""

    path: Path
    changes: tuple[TagChange, ...]
    error: str = ""


@dataclass(frozen=True, slots=True)
class AlbumTags:
    """The field changes of one album and the tag changes of each of its files."""

    album: AlbumRecord
    fields: tuple[FieldChange, ...]
    files: tuple[FileTags, ...]

    @property
    def changed(self) -> bool:
        return bool(self.fields) or any(file.changes for file in self.files)


class Retagger(Protocol):
    def retag(self, album_id: int, *, write: bool) -> AlbumTags:
        """Return how the tag rules change the album and its files.

        Unless ``write``, nothing changes; otherwise the album's fields are stored
        and each file whose tags change is written.
        """
        ...
