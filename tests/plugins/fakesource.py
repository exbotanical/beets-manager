"""A beets metadata source that answers from a JSON file instead of the network.

``fakesource.releases`` names the file; tests write it before they match.
"""

from pathlib import Path
from typing import TYPE_CHECKING, override

from beets.autotag.hooks import AlbumInfo, TrackInfo
from beets.metadata_plugins import MetadataSourcePlugin
from pydantic import BaseModel

if TYPE_CHECKING:
    from collections.abc import Sequence

    from beets.library import Item


class FakeTrack(BaseModel):
    title: str
    medium: int = 1
    medium_index: int
    length: float = 180


class FakeRelease(BaseModel):
    album_id: str
    artist: str
    album: str
    year: int
    tracks: list[FakeTrack]

    def info(self) -> AlbumInfo:
        return AlbumInfo(
            tracks=[
                TrackInfo(
                    title=track.title,
                    index=index,
                    medium=track.medium,
                    medium_index=track.medium_index,
                    length=track.length,
                    track_id=f"{self.album_id}-{index}",
                )
                for index, track in enumerate(self.tracks, start=1)
            ],
            album_id=self.album_id,
            artist=self.artist,
            album=self.album,
            year=self.year,
            data_source="FakeSource",
        )


class FakeCatalog(BaseModel):
    releases: list[FakeRelease] = []
    # A lookup raises, as a source that cannot reach its server does.
    unreachable: bool = False


class FakeSourcePlugin(MetadataSourcePlugin):
    @override
    def album_for_id(self, album_id: str) -> AlbumInfo | None:
        releases = self._catalog().releases
        return next((r.info() for r in releases if r.album_id == album_id), None)

    @override
    def track_for_id(self, track_id: str) -> TrackInfo | None:
        return None

    @override
    def candidates(
        self, items: Sequence[Item], artist: str, album: str, va_likely: bool
    ) -> list[AlbumInfo]:
        return [release.info() for release in self._catalog().releases]

    @override
    def item_candidates(self, item: Item, artist: str, title: str) -> list[TrackInfo]:
        return []

    def _catalog(self) -> FakeCatalog:
        path = Path(self.config["releases"].as_filename())
        catalog = (
            FakeCatalog.model_validate_json(path.read_text())
            if path.is_file()
            else FakeCatalog()
        )
        if catalog.unreachable:
            message = "connection refused"
            raise ConnectionError(message)
        return catalog
