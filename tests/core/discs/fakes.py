import zlib
from dataclasses import dataclass, field
from io import BytesIO
from typing import TYPE_CHECKING, override

import numpy as np
from music_manager_runtime.testing import Recording

from beets_manager.core.discs.databases import (
    AccurateRipTrack,
    CtdbEntry,
    DiscDatabaseError,
    accuraterip_path,
    ctdb_toc,
)
from beets_manager.core.discs.evidence import AccurateRipAbsent, CtdbMatch
from beets_manager.core.discs.toc import SECTOR_FRAMES, Toc
from beets_manager.core.discs.verification import Answers
from tests.fakes import piped
from tests.transcodes import CUTOFF_PCM

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path
    from typing import BinaryIO

    from beets_manager.core.discs.databases import AccurateRipEntry

type Recordings = list[tuple[tuple[str, ...], Recording]]

FRAME_BYTES = 4
WORD = 1 << 32
AR_SKIPPED = 5 * SECTOR_FRAMES
CTDB_STRIDE = 10 * SECTOR_FRAMES


def cd_pcm(sectors: int, seed: int) -> bytes:
    """Return ``sectors`` of random 16-bit stereo frames."""
    generator = np.random.default_rng(seed)
    samples = generator.integers(-(1 << 15), 1 << 15, sectors * SECTOR_FRAMES * 2)
    return samples.astype("<i2").tobytes()


def reference_crcs(
    disc: bytes, starts: Sequence[int]
) -> tuple[list[int], list[int], list[int]]:
    """Return each track's AccurateRip v1 and v2 CRCs and CTDB CRC, one frame at a time.

    ``disc`` holds the frames from the first track's start; ``starts`` are the
    tracks' first frames in it.
    """
    total = len(disc) // FRAME_BYTES
    ends = [*starts[1:], total]
    last = len(starts) - 1
    v1: list[int] = []
    v2: list[int] = []
    ctdb: list[int] = []
    for number, (start, end) in enumerate(zip(starts, ends, strict=True)):
        frames = [
            int.from_bytes(disc[at : at + FRAME_BYTES], "little")
            for at in range(start * FRAME_BYTES, end * FRAME_BYTES, FRAME_BYTES)
        ]
        length = len(frames)
        low = high = 0
        for position, frame in enumerate(frames, start=1):
            if number == 0 and position < AR_SKIPPED:
                continue
            if number == last and position > length - AR_SKIPPED:
                continue
            product = position * frame
            low += product % WORD
            high += product // WORD
        v1.append(low % WORD)
        v2.append((low + high) % WORD)
        first = start + (CTDB_STRIDE if number == 0 else 0)
        suffix = CTDB_STRIDE + total % CTDB_STRIDE if number == last else 0
        ctdb.append(
            zlib.crc32(disc[first * FRAME_BYTES : (end - suffix) * FRAME_BYTES])
        )
    return v1, v2, ctdb


class Trickle(BytesIO):
    """Reads at most 1001 bytes at a time, so that reads split frames."""

    @override
    def read(self, size: int | None = -1, /) -> bytes:
        limit = 1001 if size is None or size < 0 else min(size, 1001)
        return super().read(limit)


@dataclass
class FakeDecoder:
    """Decodes each file to the PCM that ``pcm`` maps it to, in small reads."""

    pcm: Mapping[Path, bytes]
    failing: frozenset[Path] = frozenset()
    decoded: list[Path] = field(default_factory=list["Path"])

    def __call__(self, path: Path, consume: Callable[[BinaryIO], None]) -> bool:
        self.decoded.append(path)
        consume(Trickle(self.pcm[path]))
        return path not in self.failing


@dataclass
class FakeDiscDatabases:
    """Answers from fixed entries by TOC; a TOC in ``down`` raises as a timeout does.

    ``asked`` records each lookup by its database and the path or TOC asked for.
    """

    accuraterip_entries: Mapping[str, tuple[AccurateRipEntry, ...]] = field(
        default_factory=dict[str, "tuple[AccurateRipEntry, ...]"]
    )
    ctdb_entries: Mapping[str, tuple[CtdbEntry, ...]] = field(
        default_factory=dict[str, "tuple[CtdbEntry, ...]"]
    )
    down: frozenset[str] = frozenset()
    asked: list[str] = field(default_factory=list[str])

    def accuraterip(self, toc: Toc) -> tuple[AccurateRipEntry, ...] | None:
        path = accuraterip_path(toc)
        self.asked.append(f"accuraterip {path}")
        if "accuraterip" in self.down:
            message = "AccurateRip did not answer: timed out"
            raise DiscDatabaseError(message)
        return self.accuraterip_entries.get(path)

    def ctdb(self, toc: Toc) -> tuple[CtdbEntry, ...] | None:
        text = ctdb_toc(toc)
        self.asked.append(f"ctdb {text}")
        if "ctdb" in self.down:
            message = "CTDB did not answer: timed out"
            raise DiscDatabaseError(message)
        return self.ctdb_entries.get(text)


class UnreachableDiscDatabases:
    """Fails the test that looks a disc up; unit tests reach no network."""

    def accuraterip(self, toc: Toc) -> tuple[AccurateRipEntry, ...] | None:
        raise AssertionError(toc)

    def ctdb(self, toc: Toc) -> tuple[CtdbEntry, ...] | None:
        raise AssertionError(toc)


def accuraterip_entry(crcs: Sequence[int], confidence: int) -> AccurateRipEntry:
    return tuple(AccurateRipTrack(confidence, crc) for crc in crcs)


def ctdb_entry(toc: Toc, crcs: Sequence[int], confidence: int) -> CtdbEntry:
    return CtdbEntry(
        id="42", confidence=confidence, toc=ctdb_toc(toc), crcs=tuple(crcs)
    )


def file_toc(*sectors: int) -> Toc:
    """Return the TOC of tracks of ``sectors`` each, from sector 0."""
    starts = [sum(sectors[:number]) for number in range(len(sectors))]
    return Toc(tuple(starts), sum(sectors))


# A rip of two tracks of 20 and 21 sectors, and CTDB's entry with 3 submissions.
RIP_TRACKS = (cd_pcm(20, 1), cd_pcm(21, 2))
RIP_TOC = file_toc(20, 21)
RIP_V1, RIP_V2, RIP_CTDB = reference_crcs(b"".join(RIP_TRACKS), [0, 20 * SECTOR_FRAMES])
CONFIRMING_CTDB = {ctdb_toc(RIP_TOC): (ctdb_entry(RIP_TOC, RIP_CTDB, 3),)}
CONFIRMING_DETAIL = "CTDB 42 confidence 3, 2/2 tracks; AccurateRip has no entry"
CONFIRMING_EVIDENCE = Answers(
    ctdb=CtdbMatch(entry="42", confidence=3, matched=2, tracks=2),
    accuraterip=AccurateRipAbsent(),
)
VERIFYING = "check.transcode_disc_verification = true"
PROBE_FLAC = b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'


def rip_recordings(folder: Path) -> Recordings:
    """Return the recordings of the rip's files, 01.flac and 02.flac, in ``folder``.

    Each has the cutoff of a lossy source, and decodes to the rip's PCM.
    """
    recordings: Recordings = []
    for number, pcm in enumerate(RIP_TRACKS, start=1):
        path = str(folder / f"{number:02}.flac")
        recordings += [
            (("*/ffprobe", path), Recording(stdout=PROBE_FLAC)),
            (("*/ffmpeg", path, "f32le"), Recording(stdout=CUTOFF_PCM)),
            (("*/ffmpeg", path, "s16le"), Recording(stdout=pcm)),
        ]
    return recordings


def cd_rip(folder: Path) -> Recordings:
    """Write the rip's files in ``folder``, and return every recording of a check."""
    folder.mkdir(parents=True)
    recordings: Recordings = [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), Recording()),
    ]
    for number in range(1, len(RIP_TRACKS) + 1):
        path = folder / f"{number:02}.flac"
        _ = path.write_text(f"{number}\n")
        recordings += [
            (("*/file", str(path)), Recording(stdout=b"FLAC audio bitstream data\n")),
            (("*/flac", "-t", piped(path)), Recording()),
        ]
    return [*rip_recordings(folder), *recordings]
