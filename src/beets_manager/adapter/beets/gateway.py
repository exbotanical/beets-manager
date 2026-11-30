import os
from pathlib import Path
from typing import TYPE_CHECKING

from beets.dbcore.query import ParsingError, PathQuery

from beets_manager.adapter.beets.records import album_record, item_record
from beets_manager.adapter.beets.selectors import beets_query, split_query
from beets_manager.library.selectors import QueryWords
from beets_manager.runtime.errors import LibraryError, RuleError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from beets.library import Album, Library

    from beets_manager.library.backend import FieldValue
    from beets_manager.library.records import AlbumRecord, ItemRecord
    from beets_manager.library.selectors import Selector


class BeetsLibrary:
    """A ``LibraryBackend`` over one beets library database."""

    def __init__(self, library: Library) -> None:
        self._library: Library = library

    @property
    def directory(self) -> Path:
        return Path(os.fsdecode(self._library.directory))

    def albums(self, selector: Selector | None = None) -> list[AlbumRecord]:
        query = beets_query(selector)
        return [album_record(album) for album in self._library.albums(query)]

    def album(self, album_id: int) -> AlbumRecord | None:
        album = self._library.get_album(album_id)
        return None if album is None else album_record(album)

    def album_items(self, album_id: int) -> list[ItemRecord]:
        return [item_record(item) for item in self._album(album_id).items()]

    def items_under(self, path: Path) -> list[ItemRecord]:
        query = PathQuery("path", os.fsencode(path))
        return [item_record(item) for item in self._library.items(query)]

    def set_fields(self, album_id: int, fields: Mapping[str, FieldValue]) -> None:
        album = self._album(album_id)
        for key, value in fields.items():
            if isinstance(value, tuple):
                album[key] = list(value)
            else:
                # As `beet import --set` does, so that a plugin type parses the text.
                album.set_parse(key, str(value))
        with self._library.transaction():
            album.store(inherit=True)

    def remove_album(self, album_id: int) -> None:
        album = self._library.get_album(album_id)
        if album is None:
            return
        # Album.remove removes the items one by one; one transaction commits them once.
        with self._library.transaction():
            album.remove(delete=False, with_items=True)

    def move_album(self, album_id: int) -> AlbumRecord:
        album = self._album(album_id)
        album.move()
        return album_record(album)

    def parse_query(self, text: str) -> QueryWords:
        words = split_query(text)
        try:
            _ = self._library.albums(list(words), limit=1)
        except ParsingError:
            message = f"beets rejected the query: {text}"
            raise RuleError(message) from None
        return QueryWords(words)

    def _album(self, album_id: int) -> Album:
        album = self._library.get_album(album_id)
        if album is None:
            message = f"the library has no album {album_id}"
            raise LibraryError(message)
        return album
