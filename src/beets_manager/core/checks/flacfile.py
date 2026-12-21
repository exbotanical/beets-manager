import os
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, BinaryIO

if TYPE_CHECKING:
    from pathlib import Path

# A FLAC stream starts with fLaC and its STREAMINFO block: a 4-byte block header,
# then 34 bytes, of which the last 16 are the MD5 of the decoded samples.
FLAC_MARKER = b"fLaC"
STREAMINFO_END = 42
STREAMINFO_MD5_START = 26
STREAMINFO_TYPE_MASK = 0x7F
UNSET_MD5 = bytes(16)
# An ID3v2 tag has a 10-byte header: "ID3", a 2-byte version, a flags byte, and the
# size of the tag after the header in four 7-bit bytes. Flag 0x10 adds a 10-byte
# footer after that size.
ID3V2_MARKER = b"ID3"
ID3V2_HEADER = 10
ID3V2_FLAGS = 5
ID3V2_FOOTER_FLAG = 0x10
SYNCSAFE_LIMIT = 0x80
# An ID3v1 or ID3v1.1 tag is the last 128 bytes of a file, starting with "TAG".
ID3V1_MARKER = b"TAG"
ID3V1_SIZE = 128
# A Lyrics3v2 tag, just before an ID3v1 tag, starts with "LYRICSBEGIN" and ends with
# its size in 6 decimal digits, which counts from "LYRICSBEGIN" to those digits,
# and "LYRICS200".
LYRICS3_BEGIN = b"LYRICSBEGIN"
LYRICS3_END = b"LYRICS200"
LYRICS3_SIZE_DIGITS = 6
LYRICS3_FOOTER = LYRICS3_SIZE_DIGITS + len(LYRICS3_END)
# An APEv2 tag ends with a 32-byte footer: "APETAGEX", then the little-endian 32-bit
# version, size of the items and the footer, item count, and flags, and 8 zero
# bytes. Flag bit 31 tells that a 32-byte header precedes the items, and bit 29
# that the 32 bytes are that header.
APE_MARKER = b"APETAGEX"
APE_FOOTER = 32
APE_SIZE = slice(12, 16)
APE_FLAGS = slice(20, 24)
APE_HAS_HEADER = 1 << 31
APE_IS_HEADER = 1 << 29


class Trailer(StrEnum):
    APEV2 = "APEv2"
    LYRICS3V2 = "Lyrics3v2"
    ID3V1 = "ID3v1"


@dataclass(frozen=True, slots=True)
class StreamBounds:
    """Where a file's FLAC stream starts and ends, and the tags after it.

    ``start`` is the offset of fLaC after any ID3v2 tags, None when no FLAC stream
    starts there; ``end`` is the offset of the first trailing tag, or the size.
    ``trailers`` lists the trailing tags in file order.
    """

    size: int
    start: int | None
    end: int
    trailers: tuple[Trailer, ...]

    @property
    def outside(self) -> tuple[str, ...]:
        """Return the names of the tags outside the FLAC stream, in file order."""
        prefix = ("ID3v2",) if self.start else ()
        return (*prefix, *self.trailers)


def stream_bounds(path: Path) -> StreamBounds:
    with path.open("rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        start = _stream_start(handle)
        end, trailers = _trailers(handle, size)
    return StreamBounds(size, start, end, trailers)


def streaminfo_md5(path: Path, start: int = 0) -> bytes | None:
    """Return the STREAMINFO MD5 of the FLAC stream at ``start``, zeros included.

    None when no FLAC stream with a STREAMINFO block starts there.
    """
    with path.open("rb") as handle:
        head = _read(handle, start, STREAMINFO_END)
    if (
        len(head) < STREAMINFO_END
        or not head.startswith(FLAC_MARKER)
        or head[len(FLAC_MARKER)] & STREAMINFO_TYPE_MASK != 0
    ):
        return None
    return head[STREAMINFO_MD5_START:STREAMINFO_END]


def _stream_start(handle: BinaryIO) -> int | None:
    offset = 0
    while (length := _id3v2_length(_read(handle, offset, ID3V2_HEADER))) is not None:
        offset += length
    return offset if _read(handle, offset, len(FLAC_MARKER)) == FLAC_MARKER else None


def _id3v2_length(header: bytes) -> int | None:
    if len(header) < ID3V2_HEADER or not header.startswith(ID3V2_MARKER):
        return None
    size_bytes = header[ID3V2_FLAGS + 1 :]
    if any(byte >= SYNCSAFE_LIMIT for byte in size_bytes):
        return None
    size = 0
    for byte in size_bytes:
        size = size << 7 | byte
    footer = ID3V2_HEADER if header[ID3V2_FLAGS] & ID3V2_FOOTER_FLAG else 0
    return ID3V2_HEADER + size + footer


def _trailers(handle: BinaryIO, size: int) -> tuple[int, tuple[Trailer, ...]]:
    end = size
    found: list[Trailer] = []
    if (before := _id3v1_start(handle, end)) is not None:
        end = before
        found.append(Trailer.ID3V1)
        if (before := _lyrics3v2_start(handle, end)) is not None:
            end = before
            found.append(Trailer.LYRICS3V2)
    if (before := _apev2_start(handle, end)) is not None:
        end = before
        found.append(Trailer.APEV2)
    return end, tuple(reversed(found))


def _id3v1_start(handle: BinaryIO, end: int) -> int | None:
    start = end - ID3V1_SIZE
    if start < 0 or _read(handle, start, len(ID3V1_MARKER)) != ID3V1_MARKER:
        return None
    return start


def _lyrics3v2_start(handle: BinaryIO, end: int) -> int | None:
    footer_start = end - LYRICS3_FOOTER
    if footer_start < 0:
        return None
    footer = _read(handle, footer_start, LYRICS3_FOOTER)
    digits = footer[:LYRICS3_SIZE_DIGITS]
    if footer[LYRICS3_SIZE_DIGITS:] != LYRICS3_END or not digits.isdigit():
        return None
    start = footer_start - int(digits)
    if start < 0 or _read(handle, start, len(LYRICS3_BEGIN)) != LYRICS3_BEGIN:
        return None
    return start


def _apev2_start(handle: BinaryIO, end: int) -> int | None:
    footer_start = end - APE_FOOTER
    if footer_start < 0:
        return None
    footer = _read(handle, footer_start, APE_FOOTER)
    if not footer.startswith(APE_MARKER):
        return None
    size = int.from_bytes(footer[APE_SIZE], "little")
    flags = int.from_bytes(footer[APE_FLAGS], "little")
    header = APE_FOOTER if flags & APE_HAS_HEADER else 0
    start = end - size - header
    if flags & APE_IS_HEADER or size < APE_FOOTER or start < 0:
        return None
    if header and _read(handle, start, len(APE_MARKER)) != APE_MARKER:
        return None
    return start


def _read(handle: BinaryIO, offset: int, length: int) -> bytes:
    _ = handle.seek(offset)
    return handle.read(length)
