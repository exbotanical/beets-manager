"""A beets metadata source of releases that a TOML sheet describes, one per release.

``manualrelease.directory`` names the folder of the sheets; the sheet of the
release ``manual-<SHA-256 in hex>`` is ``manual-<SHA-256 in hex>.toml`` in it. The
source searches nothing: beets finds a release only by its ID. Each item of a
release gets the sheet's ``source`` field, which the media field ``source`` writes
to the SOURCE tag; a source that is an http or https URL is also written to the
URL tag.
"""

import hashlib
import re
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, ClassVar, override
from urllib.parse import urlsplit

from beets.autotag.hooks import AlbumInfo, TrackInfo
from beets.metadata_plugins import MetadataSourcePlugin
from mediafile import (
    ASFStorageStyle,
    MediaField,
    MP3DescStorageStyle,
    MP4StorageStyle,
    StorageStyle,
)
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from beets.library import Item

DATA_SOURCE = "Manual"
ID_PREFIX = "manual-"
RELEASE_ID = re.compile(rf"{ID_PREFIX}[0-9a-f]{{64}}")
SOURCE_FIELD = "source"
URL_FIELD = "url"
URL_SCHEMES = frozenset({"http", "https"})
# The year of the oldest sound recording known, a phonautogram.
FIRST_YEAR = 1860

type Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _plausible(year: int) -> int:
    latest = datetime.now(UTC).year + 1
    if not FIRST_YEAR <= year <= latest:
        message = f"must be a year from {FIRST_YEAR} to {latest}"
        raise ValueError(message)
    return year


type Year = Annotated[int, AfterValidator(_plausible)]


class ManualTrack(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    disc: Annotated[int, Field(ge=1)]
    # The track's number on its disc.
    number: Annotated[int, Field(ge=1)]
    title: Text
    # The album artist's when unset.
    artist: Text | None = None


def _distinct(tracks: tuple[ManualTrack, ...]) -> tuple[ManualTrack, ...]:
    positions = [(track.disc, track.number) for track in tracks]
    if repeated := sorted({p for p in positions if positions.count(p) > 1}):
        listed = ", ".join(f"disc {disc} track {number}" for disc, number in repeated)
        message = f"each disc and number must be listed once: {listed}"
        raise ValueError(message)
    return tuple(sorted(tracks, key=lambda track: (track.disc, track.number)))


class ManualRelease(BaseModel):
    """A release as its sheet describes it; ``source`` is a link or a note."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")

    albumartist: Text
    album: Text
    year: Year
    original_year: Year | None = None
    label: Text
    catalognum: Text
    albumtype: Text
    media: Text
    source: Text
    tracks: Annotated[
        tuple[ManualTrack, ...], Field(min_length=1), AfterValidator(_distinct)
    ]


def parse_release(text: str) -> ManualRelease:
    """Return the release that the sheet ``text`` describes.

    Raises ``tomllib.TOMLDecodeError`` or ``pydantic.ValidationError``.
    """
    return ManualRelease.model_validate(tomllib.loads(text))


def release_id(files: Iterable[Path]) -> str:
    """Return the ID of the release of ``files``: the SHA-256 of their SHA-256s.

    The SHA-256 of each file's content, in hex, sorted, one per line, so that the
    ID depends on the audio alone and stays when the sheet changes.
    """
    digests: list[str] = []
    for path in files:
        with path.open("rb") as handle:
            digests.append(hashlib.file_digest(handle, "sha256").hexdigest())
    joined = "\n".join(sorted(digests)).encode()
    return f"{ID_PREFIX}{hashlib.sha256(joined).hexdigest()}"


def album_info(release_id: str, release: ManualRelease) -> AlbumInfo:
    """Return ``release`` as beets' candidate of the release ``release_id``."""
    discs = [track.disc for track in release.tracks]
    return AlbumInfo(
        tracks=[
            TrackInfo(
                title=track.title,
                artist=track.artist or release.albumartist,
                index=index,
                medium=track.disc,
                medium_index=track.number,
                medium_total=discs.count(track.disc),
                data_source=DATA_SOURCE,
            )
            for index, track in enumerate(release.tracks, start=1)
        ],
        album_id=release_id,
        artist=release.albumartist,
        album=release.album,
        year=release.year,
        original_year=release.original_year,
        label=release.label,
        catalognum=release.catalognum,
        albumtype=release.albumtype,
        albumtypes=[release.albumtype],
        media=release.media,
        mediums=len(set(discs)),
        data_source=DATA_SOURCE,
        manual_id=release_id,
        source=release.source,
    )


def is_url(text: str) -> bool:
    parts = urlsplit(text)
    return parts.scheme in URL_SCHEMES and bool(parts.netloc)


def add_url(tags: dict[str, object]) -> None:
    """Add the URL tag to ``tags``, which beets writes, when the source is a URL."""
    source = tags.get(SOURCE_FIELD)
    if isinstance(source, str) and is_url(source):
        tags[URL_FIELD] = source


class ManualPlugin(MetadataSourcePlugin):
    def __init__(self) -> None:
        super().__init__()
        self.config.add({"directory": ""})
        self.add_media_field(
            SOURCE_FIELD,
            MediaField(
                MP3DescStorageStyle("SOURCE"),
                MP4StorageStyle("----:com.apple.iTunes:SOURCE"),
                StorageStyle("SOURCE"),
                ASFStorageStyle("SOURCE"),
            ),
        )
        self.register_listener("write", add_url)

    @override
    def album_for_id(self, album_id: str) -> AlbumInfo | None:
        view = self.config["directory"]
        directory = view.as_str() if view.exists() else ""
        if not directory or RELEASE_ID.fullmatch(album_id) is None:
            return None
        path = Path(directory) / f"{album_id}.toml"
        if not path.is_file():
            return None
        return album_info(album_id, parse_release(path.read_text(encoding="utf-8")))

    @override
    def track_for_id(self, track_id: str) -> TrackInfo | None:
        return None

    @override
    def candidates(
        self, items: Sequence[Item], artist: str, album: str, va_likely: bool
    ) -> Iterable[AlbumInfo]:
        return ()

    @override
    def item_candidates(
        self, item: Item, artist: str, title: str
    ) -> Iterable[TrackInfo]:
        return ()
