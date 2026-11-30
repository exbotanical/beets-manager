import math
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from numpy.typing import NDArray

FRAME_SIZE = 4096
FRAMES_PER_CHUNK = 512
SAMPLE_BYTES = 4
CHUNK_BYTES = FRAME_SIZE * FRAMES_PER_CHUNK * SAMPLE_BYTES
SILENT_DBFS = -200.0


@dataclass(frozen=True, slots=True)
class Cutoff:
    drop_db: float
    edge_hz: int

    def describe(self) -> str:
        return f"{math.trunc(self.drop_db)} dB drop at {self.edge_hz // 1000} kHz"


@dataclass(frozen=True, slots=True)
class CutoffThresholds:
    drop_db: float
    audible_dbfs: float
    min_sample_rate_hz: int


class BandAccumulator:
    """Sums the power spectra of consecutive Hann-windowed frames of mono samples."""

    def __init__(self, frame_size: int = FRAME_SIZE) -> None:
        self._frame_size: int = frame_size
        self._window: NDArray[np.float64] = np.hanning(frame_size)
        self._power: NDArray[np.float64] = np.zeros(frame_size // 2 + 1)
        self._frames: int = 0
        self._pending: NDArray[np.float32] = np.empty(0, dtype=np.float32)

    def add(self, samples: NDArray[np.float32]) -> None:
        joined = np.concatenate((self._pending, samples))
        whole = len(joined) // self._frame_size * self._frame_size
        frames = joined[:whole].reshape(-1, self._frame_size) * self._window
        self._power += (np.abs(np.fft.rfft(frames, axis=1)) ** 2).sum(axis=0)
        self._frames += len(frames)
        self._pending = joined[whole:]

    def band_levels_dbfs(
        self, sample_rate: int, edges: Sequence[int]
    ) -> tuple[float, ...]:
        # By Parseval's theorem, twice a one-sided bin's power over N times the window
        # energy is that bin's share of the signal's mean square; 0 dBFS is a mean
        # square of 1.
        if self._frames == 0:
            return tuple(SILENT_DBFS for _ in pairwise(edges))
        scale = 2 / (self._frame_size * float(np.sum(self._window**2)) * self._frames)
        frequencies = np.fft.rfftfreq(self._frame_size, 1 / sample_rate)
        return tuple(
            _dbfs(
                float(self._power[(frequencies >= lower) & (frequencies < upper)].sum())
                * scale
            )
            for lower, upper in pairwise(edges)
        )


def band_levels_dbfs(
    chunks: Iterable[NDArray[np.float32]], sample_rate: int, edges: Sequence[int]
) -> tuple[float, ...]:
    accumulator = BandAccumulator()
    for chunk in chunks:
        accumulator.add(chunk)
    return accumulator.band_levels_dbfs(sample_rate, edges)


def find_cutoff(
    levels: Sequence[float],
    edges: Sequence[int],
    sample_rate: int,
    thresholds: CutoffThresholds,
) -> Cutoff | None:
    # The steepest drop between adjacent bands whose lower band is audible, at the
    # upper band's lower edge, as soulseek_check's awk program computes it.
    if sample_rate < thresholds.min_sample_rate_hz:
        return None
    steepest: Cutoff | None = None
    for (_, previous), (index, level) in pairwise(enumerate(levels)):
        drop = previous - level
        if previous > thresholds.audible_dbfs and drop > (
            steepest.drop_db if steepest else 0
        ):
            steepest = Cutoff(drop, edges[index])
    if steepest is None or steepest.drop_db < thresholds.drop_db:
        return None
    return steepest


def _dbfs(mean_square: float) -> float:
    if mean_square <= 0:
        return SILENT_DBFS
    return max(SILENT_DBFS, 10 * math.log10(mean_square))
