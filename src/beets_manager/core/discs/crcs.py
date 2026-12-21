import bisect
import zlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO

import numpy as np

from beets_manager.core.discs.toc import SECTOR_FRAMES

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from beets_manager.core.discs.toc import Layout, Toc

# A frame is one 16-bit little-endian sample per channel of stereo audio, which
# AccurateRip reads as one 32-bit little-endian word.
FRAME_BYTES = 4
WORD_MASK = 0xFFFF_FFFF
WORD_BITS = 32
CHUNK_BYTES = 1 << 20
# AccurateRip leaves out the first five sectors of the first track but the last
# frame of the fifth, and the last five sectors of the last track (CUETools
# AccurateRip.cs CRCV2).
ACCURATERIP_SKIPPED_FRAMES = 5 * SECTOR_FRAMES
# CTDB's stride of ten sectors (CUETools CUEToolsDB.cs Init). Its track CRCs leave
# out one stride at the start of the first track, and one stride and the remainder
# of the disc's length by the stride at the end of the last (CDRepair.cs
# CDRepairEncode.TrackCRC and the laststride of CDRepair).
CTDB_STRIDE_FRAMES = 10 * SECTOR_FRAMES
CTDB_HELD_BYTES = 2 * CTDB_STRIDE_FRAMES * FRAME_BYTES

# Decodes a file to 16-bit stereo PCM for the consumer; False when it cannot.
type Decode = Callable[[Path, Callable[[BinaryIO], None]], bool]


@dataclass(frozen=True, slots=True)
class TrackCrcs:
    """A track's AccurateRip v1 and v2 CRCs, and its CTDB CRC, at read offset 0."""

    accuraterip_v1: int
    accuraterip_v2: int
    ctdb: int


@dataclass(frozen=True, slots=True)
class DiscCrcs:
    toc: Toc
    tracks: tuple[TrackCrcs, ...]


def ctdb_suffix_frames(audio_frames: int) -> int:
    """Return the frames that CTDB leaves out at the end of a disc's last track."""
    return CTDB_STRIDE_FRAMES + audio_frames % CTDB_STRIDE_FRAMES


def disc_crcs(layout: Layout, decode: Decode) -> DiscCrcs | str:
    """Decode a disc's files once and return the CRCs of each of its tracks.

    The files hold the disc from its first track's start. A file that cannot be
    decoded, or that does not decode to whole stereo frames, and files whose
    lengths do not fit the layout's TOC give the reason instead.
    """
    disc = _Disc()
    lengths: list[int] = []
    for index, path in enumerate(layout.files):
        start = disc.position
        disc.announce(layout.starts(index, start))
        if not decode(path, disc.read):
            return f"ffmpeg cannot decode {path.name}"
        if not disc.whole_frames:
            return f"{path.name} does not decode to whole stereo frames"
        lengths.append(disc.position - start)
    toc = layout.toc_of(lengths)
    if isinstance(toc, str):
        return toc
    suffix = ctdb_suffix_frames(toc.audio_frames)
    last = len(disc.tracks) - 1
    tracks = tuple(
        track.finish(last=number == last, suffix_frames=suffix)
        for number, track in enumerate(disc.tracks)
    )
    return DiscCrcs(toc, tracks)


class _Disc:
    """Splits the frames of a disc's files into tracks at the announced starts."""

    def __init__(self) -> None:
        self.position: int = 0
        self.tracks: list[_Track] = []
        self._starts: list[int] = []
        self._partial: bytes = b""

    @property
    def whole_frames(self) -> bool:
        return not self._partial

    def announce(self, starts: tuple[int, ...]) -> None:
        for start in starts:
            bisect.insort(self._starts, start)

    def read(self, output: BinaryIO) -> None:
        while chunk := output.read(CHUNK_BYTES):
            self._add(chunk)

    def _add(self, chunk: bytes) -> None:
        data = self._partial + chunk
        whole = len(data) - len(data) % FRAME_BYTES
        self._partial = data[whole:]
        data = data[:whole]
        while data:
            frames = len(data) // FRAME_BYTES
            if not self._starts or self._starts[0] >= self.position + frames:
                self._feed(data)
                return
            cut = max(0, self._starts.pop(0) - self.position) * FRAME_BYTES
            self._feed(data[:cut])
            self.tracks.append(_Track(first=not self.tracks))
            data = data[cut:]

    def _feed(self, data: bytes) -> None:
        if data:
            self.tracks[-1].add(data)
            self.position += len(data) // FRAME_BYTES


class _Track:
    """Sums one track's CRCs frame by frame, before the track's end is known.

    The AccurateRip sums include the last five sectors, which ``finish`` takes
    out of the last track; the CTDB CRC lags by two strides, so that ``finish``
    can leave the end of the last track out.
    """

    def __init__(self, *, first: bool) -> None:
        self._first: bool = first
        self._frames: int = 0
        self._low: int = 0
        self._high: int = 0
        self._tail: bytes = b""
        self._crc: int = 0
        self._held: bytes = b""

    def add(self, data: bytes) -> None:
        low, high = _weighted_sums(data, self._frames + 1, self._first_counted)
        self._low += low
        self._high += high
        tail_bytes = ACCURATERIP_SKIPPED_FRAMES * FRAME_BYTES
        self._tail = (self._tail + data[-tail_bytes:])[-tail_bytes:]
        skipped = max(0, CTDB_STRIDE_FRAMES - self._frames) if self._first else 0
        held = self._held + data[skipped * FRAME_BYTES :]
        released = max(0, len(held) - CTDB_HELD_BYTES)
        self._crc = zlib.crc32(held[:released], self._crc)
        self._held = held[released:]
        self._frames += len(data) // FRAME_BYTES

    def finish(self, *, last: bool, suffix_frames: int) -> TrackCrcs:
        low, high, held = self._low, self._high, self._held
        if last:
            first_of_tail = self._frames - len(self._tail) // FRAME_BYTES + 1
            tail = _weighted_sums(self._tail, first_of_tail, self._first_counted)
            low, high = low - tail[0], high - tail[1]
            held = held[: max(0, len(held) - suffix_frames * FRAME_BYTES)]
        return TrackCrcs(
            accuraterip_v1=low & WORD_MASK,
            accuraterip_v2=(low + high) & WORD_MASK,
            ctdb=zlib.crc32(held, self._crc),
        )

    @property
    def _first_counted(self) -> int:
        """Return the position, from 1, of the first frame that AccurateRip sums."""
        return ACCURATERIP_SKIPPED_FRAMES if self._first else 1


def _weighted_sums(data: bytes, position: int, first_counted: int) -> tuple[int, int]:
    """Return the sums of the low and high words of each frame times its position.

    The frames of ``data`` have the positions from ``position`` on; frames before
    ``first_counted`` count as zero (CUETools AccurateRip.cs CalculateCRCs).
    """
    frames = np.frombuffer(data, dtype="<u4").astype(np.uint64)
    positions = np.arange(position, position + len(frames), dtype=np.uint64)
    products = np.where(positions >= first_counted, frames * positions, 0)
    low = int(np.bitwise_and(products, WORD_MASK).sum(dtype=np.uint64))
    high = int(np.right_shift(products, WORD_BITS).sum(dtype=np.uint64))
    return low, high
