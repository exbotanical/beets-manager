import os
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.library.records import AlbumRecord, ItemRecord

if TYPE_CHECKING:
    from beets.library import Album, Item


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
        }
    )


def _path(value: bytes | None) -> Path | None:
    return Path(os.fsdecode(value)) if value else None
