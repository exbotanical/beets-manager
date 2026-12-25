import os
from typing import TYPE_CHECKING

from beets.dbcore.query import ParsingError, PathQuery
from beets.library import Library

from beets_manager.adapters.beets.records import (
    album_record,
    assign_fields,
    item_record,
)
from beets_manager.adapters.beets.selectors import beets_query, split_query
from beets_manager.common.errors import LibraryError, RuleError
from beets_manager.core.library.selectors import QueryWords

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from beets.library import Album

    from beets_manager.core.library.backend import FieldValue
    from beets_manager.core.library.records import AlbumRecord, ItemRecord
    from beets_manager.core.library.selectors import Selector


class ClosableLibrary(Library):
    """A beets library whose opener closes it.

    beets opens one database connection per thread that uses a library, and only
    ``Database._close``, which beet calls as it exits, closes them.
    """

    def close(self) -> None:
        """Close the connection of each thread; a later query opens a new one."""
        self._close()


class BeetsLibrary:
    """A ``LibraryBackend`` over one beets library database."""

    def __init__(self, library: Library) -> None:
        self._library: Library = library

    @property
    def directory(self) -> Path:
        return self._library.directory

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
        assign_fields(album, fields)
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


class OpenLibrary(BeetsLibrary):
    """A ``BeetsLibrary`` over a library that it owns, which ``close`` closes."""

    def __init__(self, library: ClosableLibrary) -> None:
        super().__init__(library)
        self._owned: ClosableLibrary = library

    def close(self) -> None:
        self._owned.close()
