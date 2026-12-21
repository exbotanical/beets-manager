from dataclasses import dataclass
from itertools import accumulate, pairwise
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

# The stereo frames of one CD sector, 1/75 of a second of 44.1 kHz audio.
SECTOR_FRAMES = 588
MAX_TRACKS = 99


@dataclass(frozen=True, slots=True)
class Toc:
    """The table of contents of an audio CD, in sectors after the lead-in.

    ``starts`` holds each track's first sector, and ``leadout`` the sector after
    the last track.
    """

    starts: tuple[int, ...]
    leadout: int

    @property
    def audio_frames(self) -> int:
        """Return the frames from the start of the first track to the lead-out."""
        return (self.leadout - self.starts[0]) * SECTOR_FRAMES


def toc_problem(toc: Toc) -> str | None:
    """Return why ``toc`` cannot be a CD's, or None when it can."""
    if not 1 <= len(toc.starts) <= MAX_TRACKS:
        return f"its TOC lists {len(toc.starts)} tracks"
    bounds = (*toc.starts, toc.leadout)
    if any(later <= earlier for earlier, later in pairwise(bounds)):
        return "the tracks of its TOC do not follow each other"
    return None


@dataclass(frozen=True, slots=True)
class DiscToc:
    """A disc's audio files, in order, and the TOC that its rip log records.

    The audio files hold the disc from the start of its first track to the
    lead-out.
    """

    source: str
    files: tuple[Path, ...]
    toc: Toc

    def starts(self, index: int, position: int) -> tuple[int, ...]:
        """Return where the tracks start, in frames from the first track.

        The log gives every start before the first file; ``position`` is unused.
        """
        del position
        if index:
            return ()
        first = self.toc.starts[0]
        return tuple((start - first) * SECTOR_FRAMES for start in self.toc.starts)

    def toc_of(self, lengths: Sequence[int]) -> Toc | str:
        """Return the TOC, when the files' ``lengths`` in frames fill it exactly."""
        total = sum(lengths)
        if total != self.toc.audio_frames:
            return (
                f"the audio is {total} samples long, and the TOC of {self.source}"
                f" gives {self.toc.audio_frames}"
            )
        return self.toc


@dataclass(frozen=True, slots=True)
class FileToc:
    """A disc's audio files, in order, and the sectors of each where tracks start.

    ``offsets`` holds, for each file, the sector of the file at which each track
    starts, as a cue sheet gives them; without one, each file is one track. The
    first track starts at the first sector of the first file, and ``source``
    names the cue sheet, empty without one.
    """

    source: str
    files: tuple[Path, ...]
    offsets: tuple[tuple[int, ...], ...]

    def starts(self, index: int, position: int) -> tuple[int, ...]:
        """Return where the tracks of a file start, in frames from the first track.

        ``position`` is the frame at which the file starts.
        """
        return tuple(
            position + sector * SECTOR_FRAMES for sector in self.offsets[index]
        )

    def toc_of(self, lengths: Sequence[int]) -> Toc | str:
        """Return the TOC that the files' ``lengths`` in frames and the offsets give."""
        uneven = next(
            (
                path
                for path, length in zip(self.files, lengths, strict=True)
                if length % SECTOR_FRAMES
            ),
            None,
        )
        if uneven is not None:
            whole = f"{uneven.name} is not a whole number of CD sectors"
            if self.source:
                return f"{whole}, as {self.source} needs"
            return f"no rip log or cue sheet gives a TOC, and {whole}"
        sectors = [length // SECTOR_FRAMES for length in lengths]
        firsts = accumulate(sectors[:-1], initial=0)
        starts = tuple(
            first + offset
            for first, offsets in zip(firsts, self.offsets, strict=True)
            for offset in offsets
        )
        toc = Toc(starts, sum(sectors))
        if (problem := toc_problem(toc)) is not None:
            return f"{self.source or 'the audio files'}: {problem}"
        return toc


type Layout = DiscToc | FileToc
