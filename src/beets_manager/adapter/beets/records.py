import os
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.library.records import AlbumRecord, ItemRecord

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets.library import Album, Item, LibModel

    from beets_manager.library.backend import FieldValue


def release_id_text(album_id: object) -> str:
    """Return a beets ``AlbumInfo.album_id`` as text, or an empty string when unset.

    beets annotates ``album_id`` as ``str | None``, but its Discogs source stores the
    integer Discogs release ID there (``beetsplug/discogs/__init__.py:464``).
    """
    return "" if album_id is None else str(album_id)


def album_record(album: Album) -> AlbumRecord:
    try:
        folder = album.item_dir()
    except ValueError:
        folder = None
    return AlbumRecord.model_validate(
        {
            "id": album.id,
            "albumartist": album.albumartist,
            "album": album.album,
            "year": album.year,
            "mb_albumid": album.mb_albumid,
            "path": _path(folder),
            "artpath": _path(album.artpath),
            "genres": album.genres,
            "category": album.get("category", ""),
            # Untyped flexible attributes read back as text, so archive=1 is "1".
            "archive": album.get("archive", False),
            "missing": album.get("missing", 0),
            "missing_note": album.get("missing_note", ""),
        }
    )


def item_record(item: Item) -> ItemRecord:
    return ItemRecord.model_validate(
        {
            "id": item.id,
            "album_id": item.album_id,
            "path": _path(item.path),
            "title": item.title,
            "disc": item.disc,
            "track": item.track,
            "format": item.format,
        }
    )


def _path(value: bytes | None) -> Path | None:
    return Path(os.fsdecode(value)) if value else None


def assign_fields(model: LibModel, fields: Mapping[str, FieldValue]) -> None:
    """Set ``fields`` on ``model`` without storing it, as text that beets parses.

    As ``beet import --set`` does, so that a plugin's field type parses the text; a
    tuple sets a multi-value field such as ``genres``.
    """
    for key, value in fields.items():
        if isinstance(value, tuple):
            model[key] = list(value)
        else:
            model.set_parse(key, str(value))
