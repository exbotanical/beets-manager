import os
from pathlib import Path
from typing import TYPE_CHECKING

from beets.library import Album, Item

from beets_manager.core.library.records import AlbumRecord, ItemRecord

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets.library import LibModel

    from beets_manager.core.library.backend import FieldValue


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
            "manual_id": album.get("manual_id", ""),
            "discogs_albumid": album.discogs_albumid,
            "path": _path(folder),
            "artpath": _path(album.artpath),
            "genres": album.genres,
            "category": album.get("category", ""),
            "missing": album.get("missing", 0),
            "missing_note": album.get("missing_note", ""),
            "check_overrides": album.get("check_overrides", ""),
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


def album_fields(fields: Mapping[str, FieldValue]) -> dict[str, FieldValue]:
    """Return the ``fields`` that are no fields of items alone."""
    item_only = Item.all_keys() - Album.all_keys()
    return {key: value for key, value in fields.items() if key not in item_only}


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
