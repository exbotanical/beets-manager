# Mirrors beets 2.14.1 beets/metadata_plugins.py for what beets-manager uses; beets
# takes *args and **kwargs in each plugin's __init__ (beets/metadata_plugins.py:199,
# :365), which type checkers read as arguments of unknown type, and its plugins
# subclass the BeetsPlugin of beets/plugins.py, whose listeners
# typings/beets/plugins.pyi corrects.

from abc import abstractmethod
from collections.abc import Iterable, Sequence
from typing import Literal, NamedTuple, TypedDict

from beets.autotag.hooks import AlbumInfo, TrackInfo
from beets.library import Item
from beets.plugins import BeetsPlugin

type QueryType = Literal["album", "track"]

def album_for_id(_id: str, data_source: str) -> AlbumInfo | None: ...
def get_metadata_source(name: str) -> MetadataSourcePlugin | None: ...

class MetadataSourcePlugin(BeetsPlugin):
    data_source: str
    def __init__(self, name: str | None = None) -> None: ...
    @abstractmethod
    def album_for_id(self, album_id: str) -> AlbumInfo | None: ...
    @abstractmethod
    def track_for_id(self, track_id: str) -> TrackInfo | None: ...
    @abstractmethod
    def candidates(
        self, items: Sequence[Item], artist: str, album: str, va_likely: bool
    ) -> Iterable[AlbumInfo]: ...
    @abstractmethod
    def item_candidates(
        self, item: Item, artist: str, title: str
    ) -> Iterable[TrackInfo]: ...

class IDResponse(TypedDict):
    id: str

class SearchParams(NamedTuple):
    query_type: QueryType
    query: str
    filters: dict[str, str]
    limit: int

class SearchApiMetadataSourcePlugin[R: IDResponse](MetadataSourcePlugin):
    @abstractmethod
    def get_search_query_with_filters(
        self,
        query_type: QueryType,
        items: Sequence[Item],
        artist: str,
        name: str,
        va_likely: bool,
    ) -> tuple[str, dict[str, str]]: ...
    @abstractmethod
    def get_search_response(self, params: SearchParams) -> Sequence[R]: ...
    def candidates(
        self, items: Sequence[Item], artist: str, album: str, va_likely: bool
    ) -> Iterable[AlbumInfo]: ...
    def item_candidates(
        self, item: Item, artist: str, title: str
    ) -> Iterable[TrackInfo]: ...
