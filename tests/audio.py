import struct
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

SAMPLE_RATE = 44100
CHANNELS = 2
BITS_PER_SAMPLE = 16
STREAMINFO = 0
VORBIS_COMMENT = 4
LAST_BLOCK = 0x80
# A STREAMINFO MD5 of zeros tells that the encoder computed none.
UNSET_MD5 = bytes(16)


def write_flac(
    path: Path, tags: Mapping[str, str], seconds: int = 180, md5: bytes = UNSET_MD5
) -> None:
    """Write a FLAC file of metadata blocks only, which tag readers accept.

    ``md5`` is the STREAMINFO MD5 of the decoded samples; all zeros leaves it unset.
    """
    samples = seconds * SAMPLE_RATE
    packed = (
        (SAMPLE_RATE << 44)
        | ((CHANNELS - 1) << 41)
        | ((BITS_PER_SAMPLE - 1) << 36)
        | samples
    )
    info = struct.pack(">HH", 4096, 4096) + bytes(6) + packed.to_bytes(8) + md5
    vendor = b"beets-manager tests"
    comments = [f"{key}={value}".encode() for key, value in tags.items()]
    body = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(comments))
    body += b"".join(struct.pack("<I", len(comment)) + comment for comment in comments)
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(
        b"fLaC" + _block(STREAMINFO, info) + _block(VORBIS_COMMENT | LAST_BLOCK, body)
    )


def _block(header: int, data: bytes) -> bytes:
    return bytes([header]) + len(data).to_bytes(3) + data


def id3v1(title: str = "One") -> bytes:
    """Return an ID3v1.1 tag, which ends a file."""
    return b"TAG" + title.encode().ljust(124, b"\0") + b"\x0c"


def lyrics3v2(lyrics: str = "la la") -> bytes:
    """Return a Lyrics3v2 tag, which an ID3v1 tag follows."""
    body = b"LYRICSBEGIN" + b"LYR" + f"{len(lyrics):05}".encode() + lyrics.encode()
    return body + f"{len(body):06}".encode() + b"LYRICS200"


def apev2(*, header: bool = True, title: str = "One") -> bytes:
    """Return an APEv2 tag of one item, with or without its header."""
    item = len(title).to_bytes(4, "little") + bytes(4) + b"Title\0" + title.encode()
    size = len(item) + 32
    has_header = 1 << 31
    flags = has_header if header else 0

    def frame(extra: int) -> bytes:
        fields = (2000, size, 1, flags | extra)
        numbers = b"".join(value.to_bytes(4, "little") for value in fields)
        return b"APETAGEX" + numbers + bytes(8)

    return (frame(1 << 29) if header else b"") + item + frame(0)


def id3v2(padding: int = 20, *, footer: bool = False) -> bytes:
    """Return an ID3v2.4 tag of only padding, which starts a file."""
    size = bytes((padding >> shift) & 0x7F for shift in (21, 14, 7, 0))
    flags = 0x10 if footer else 0
    tail = b"3DI\x04\x00" + bytes([flags]) + size if footer else b""
    return b"ID3\x04\x00" + bytes([flags]) + size + bytes(padding) + tail


def vorbis_comments(path: Path) -> dict[str, list[str]]:
    """Return the Vorbis comments of a FLAC file by lowercase name, in file order."""
    data = path.read_bytes()
    offset = len(b"fLaC")
    comments: dict[str, list[str]] = {}
    last = False
    while not last:
        header = data[offset]
        last = bool(header & LAST_BLOCK)
        size = int.from_bytes(data[offset + 1 : offset + 4])
        body = data[offset + 4 : offset + 4 + size]
        offset += 4 + size
        if header & ~LAST_BLOCK == VORBIS_COMMENT:
            comments = _comments(body)
    return comments


def _comments(body: bytes) -> dict[str, list[str]]:
    (vendor,) = struct.unpack_from("<I", body)
    position = 4 + vendor
    (count,) = struct.unpack_from("<I", body, position)
    position += 4
    comments: dict[str, list[str]] = {}
    for _ in range(count):
        (length,) = struct.unpack_from("<I", body, position)
        key, _, value = (
            body[position + 4 : position + 4 + length].decode().partition("=")
        )
        comments.setdefault(key.lower(), []).append(value)
        position += 4 + length
    return comments
