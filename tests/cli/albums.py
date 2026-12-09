from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from music_manager_runtime.testing import Recording

from tests.audio import write_flac
from tests.fakes import piped
from tests.plugins.fakesource import FakeRelease, FakeTrack

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

type Recordings = list[tuple[tuple[str, ...], Recording]]

PROBE = b'{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'
# The first bytes by which file and fetchart tell the image types apart.
JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00"
PNG = b"\x89PNG\r\n\x1a\n"
MIME_TYPES = {JPEG: "image/jpeg", PNG: "image/png"}
CONTENT = {JPEG: b"JPEG image data\n", PNG: b"PNG image data\n"}


@dataclass(frozen=True, slots=True)
class AlbumFolder:
    """A download folder of FLAC files whose tags match ``release``.

    ``images`` maps a file name to the image type its content starts with; each
    image's content ends with its name, so no two images are equal.
    """

    folder: Path
    release: FakeRelease
    images: Mapping[str, bytes] = field(default_factory=lambda: {"cover.jpg": JPEG})
    others: Sequence[str] = ()
    # Tags that each audio file has besides those of its track.
    tags: Mapping[str, str] = field(default_factory=dict[str, str])

    def write(self) -> Recordings:
        """Write the files and return the recordings of every tool run on them."""
        recordings: Recordings = [
            (("*/clamdscan", "--ping"), Recording()),
            (("*/clamdscan", "--file-list=*"), Recording()),
        ]
        for name, kind in self.images.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_bytes(kind + name.encode())
            # By stem: an image renamed by content is read again under its new name.
            stem = name.rpartition(".")[0] or name
            mime = f"{MIME_TYPES[kind]}\n".encode()
            recordings += [
                (("*/file", "--mime-type", f"*/{stem}*"), Recording(stdout=mime)),
                (("*/file", f"*/{stem}*"), Recording(stdout=CONTENT[kind])),
            ]
        for name in self.others:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(f"{name}\n")
        for number, track in enumerate(self.release.tracks, start=1):
            recordings += self._track(number, track)
        recordings.append(
            (("*/file", "--mime-type"), Recording(stdout=b"text/plain\n"))
        )
        return recordings

    def _track(self, number: int, track: FakeTrack) -> Recordings:
        path = self.folder / f"{number:02}.flac"
        write_flac(
            path,
            {
                "TITLE": track.title,
                "TRACKNUMBER": str(number),
                "ARTIST": self.release.artist,
                "ALBUM": self.release.album,
                "DATE": str(self.release.year),
                **self.tags,
            },
        )
        return [
            (("*/file", "--mime-type", str(path)), Recording(stdout=b"audio/flac\n")),
            (("*/file", str(path)), Recording(stdout=b"FLAC audio bitstream data\n")),
            (("*/ffprobe", str(path)), Recording(stdout=PROBE)),
            (("*/ffmpeg", str(path), "hash"), Recording()),
            (("*/flac", "-t", piped(path)), Recording()),
        ]


def release(
    album_id: str, artist: str, album: str, titles: Sequence[str]
) -> FakeRelease:
    return FakeRelease(
        album_id=album_id,
        artist=artist,
        album=album,
        year=1974,
        tracks=[
            FakeTrack(title=title, medium_index=index)
            for index, title in enumerate(titles, start=1)
        ],
    )
