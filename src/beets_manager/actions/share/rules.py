import shlex
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Annotated, Literal, override

from music_manager_runtime.config import AbsolutePath, FrozenModel
from pydantic import Field

from beets_manager.core.library.selectors import AllOf, FieldEquals, ItemsUnder

if TYPE_CHECKING:
    from beets_manager.core.library.backend import LibraryBackend
    from beets_manager.core.library.selectors import Selector

type Text = Annotated[str, Field(min_length=1)]


class Rule(FrozenModel, ABC):
    """Selects albums by a stored criterion, so later imports join its selection."""

    exclude: bool = False

    @abstractmethod
    def selector(self, library: LibraryBackend) -> Selector: ...

    @abstractmethod
    def options(self) -> list[str]:
        """Return the share add options that build this rule."""

    def describe(self) -> str:
        return shlex.join([*(["--exclude"] if self.exclude else []), *self.options()])


class ArtistRule(Rule):
    kind: Literal["artist"] = "artist"
    artist: Text

    @override
    def selector(self, library: LibraryBackend) -> Selector:
        return FieldEquals("albumartist", self.artist)

    @override
    def options(self) -> list[str]:
        return ["--artist", self.artist]


class AlbumRule(Rule):
    kind: Literal["album"] = "album"
    album: Text
    artist: Text | None = None

    @override
    def selector(self, library: LibraryBackend) -> Selector:
        album = FieldEquals("album", self.album)
        if self.artist is None:
            return album
        return AllOf((FieldEquals("albumartist", self.artist), album))

    @override
    def options(self) -> list[str]:
        artist = [] if self.artist is None else ["--artist", self.artist]
        return [*artist, "--album", self.album]


class PathRule(Rule):
    kind: Literal["path"] = "path"
    path: AbsolutePath

    @override
    def selector(self, library: LibraryBackend) -> Selector:
        return ItemsUnder(self.path)

    @override
    def options(self) -> list[str]:
        return ["--path", str(self.path)]


class QueryRule(Rule):
    """A query in the library backend's own syntax; another backend may reject it."""

    kind: Literal["query"] = "query"
    query: Text

    @override
    def selector(self, library: LibraryBackend) -> Selector:
        return library.parse_query(self.query)

    @override
    def options(self) -> list[str]:
        return ["--query", self.query]


type ShareRule = Annotated[
    ArtistRule | AlbumRule | PathRule | QueryRule, Field(discriminator="kind")
]


class RulesFile(FrozenModel):
    rule: tuple[ShareRule, ...] = ()
