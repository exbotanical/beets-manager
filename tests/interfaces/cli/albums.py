import glob
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from music_manager_runtime.testing import Recording

from tests.audio import UNSET_MD5, write_flac
from tests.fakes import piped
from tests.plugins.fakesource import FakeRelease, FakeTrack

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

type Recordings = list[tuple[tuple[str, ...], Recording]]

PROBE = b'{"streams": [{"codec_name": "mp3", "sample_rate": "44100"}]}'
# One-pixel images that a browser decodes; file and fetchart tell the types apart by
# their first bytes, and a browser ignores the name that follows each.
_JPEG_HEX = (
    "ffd8ffe000104a46494600010100000100010000ffdb004300ffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffc0000b080001000101011100ffc400140001000000000000000000000000"
    "00000000ffc40014100100000000000000000000000000000000ffda0008010100003f003fffd9"
)
_PNG_HEX = (
    "89504e470d0a1a0a0000000d49484452000000010000000108000000003a7e9b550000000a494441"
    "5478da6368000000820081da45083b0000000049454e44ae426082"
)
JPEG = bytes.fromhex(_JPEG_HEX)
PNG = bytes.fromhex(_PNG_HEX)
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
    # How long each recorded scan, probe, hash, and decode test takes to answer.
    seconds: float = 0
    # Bytes that follow the FLAC stream of the first track, such as an ID3v1 tag.
    trailer: bytes = b""

    def write(self) -> Recordings:
        """Write the files and return the recordings of every tool run on them."""
        root = glob.escape(str(self.folder))
        recordings: Recordings = [
            (("*/clamdscan", "--ping"), Recording()),
            (("*/clamdscan", "--file-list=*"), Recording(seconds=self.seconds)),
        ]
        for name, kind in self.images.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_bytes(kind + name.encode())
            # By stem: an image renamed by content is read again under its new name.
            stem = name.rpartition(".")[0] or name
            mime = f"{MIME_TYPES[kind]}\n".encode()
            recordings += [
                (
                    ("*/file", "--mime-type", f"{root}/{stem}*"),
                    Recording(stdout=mime),
                ),
                # The content check reads the library copies too.
                (("*/file", "-b", f"*/{stem}*"), Recording(stdout=CONTENT[kind])),
            ]
        for name in self.others:
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            _ = path.write_text(f"{name}\n")
        for number, track in enumerate(self.release.tracks, start=1):
            recordings += self._track(number, track)
        if self.trailer:
            # The import strips the trailer from its copy and tests the copy.
            recordings.append((("*/flac", "-t", "-s", "--", "*.strip"), Recording()))
        recordings.append(
            (
                ("*/file", "--mime-type", f"{root}/*"),
                Recording(stdout=b"text/plain\n"),
            )
        )
        return recordings

    def _track(self, number: int, track: FakeTrack) -> Recordings:
        path = self.folder / f"{number:02}.flac"
        trailer = self.trailer if number == 1 else b""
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
            # A set MD5 lets the stripper compare the stream without decoding it.
            md5=bytes(range(16)) if trailer else UNSET_MD5,
        )
        if trailer:
            with path.open("ab") as file:
                _ = file.write(trailer)
        # A folder name can have glob characters, such as brackets.
        name = glob.escape(str(path))
        return [
            (("*/file", "--mime-type", name), Recording(stdout=b"audio/flac\n")),
            (("*/file", name), Recording(stdout=b"FLAC audio bitstream data\n")),
            (("*/ffprobe", name), Recording(stdout=PROBE, seconds=self.seconds)),
            (("*/ffmpeg", name, "hash"), Recording(seconds=self.seconds)),
            (("*/flac", "-t", piped(name)), Recording(seconds=self.seconds)),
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
