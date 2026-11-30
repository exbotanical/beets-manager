import math

import numpy as np
import pytest

from beets_manager.checks.spectrum import (
    SILENT_DBFS,
    BandAccumulator,
    CutoffThresholds,
    band_levels_dbfs,
    find_cutoff,
)

EDGES = (13000, 14000, 15000, 16000, 17000, 18000, 19000, 20000)
THRESHOLDS = CutoffThresholds(drop_db=30, audible_dbfs=-90, min_sample_rate_hz=44100)
INF = SILENT_DBFS

# The six spectra of soulseek_check_shpec.bash, bands from 13 kHz upward, with
# astats' -inf read as -200 dB.
SPECTRA = [
    (44100, (-45.8, -46.1, -46.4, -46.7, -46.9, -47.2, -47.3)),
    (44100, (-46.2, -46.4, -46.8, -49.7, -102.1, -103.9, -104.7)),
    (44100, (-108.0, -108.9, -109.9, -108.1, -110.2, -109.3, -110.1)),
    (44100, (-56.4, -60.7, -66.0, -72.3, -79.5, -88.5, -99.5)),
    (44100, (-46.4, -46.6, -47.0, -47.4, -53.9, -108.6, -111.8)),
    (22050, (-40.0, -40.0, -40.0, INF, INF, INF, INF)),
]


def test_cutoff() -> None:
    found = [find_cutoff(levels, EDGES, rate, THRESHOLDS) for rate, levels in SPECTRA]
    rendered = "".join(f"[{cutoff.describe() if cutoff else ''}]" for cutoff in found)
    assert rendered == "[][52 dB drop at 17 kHz][][][54 dB drop at 18 kHz][]"


def _sine(
    frequency: float, amplitude: float, seconds: float = 2.0
) -> np.ndarray[tuple[int], np.dtype[np.float32]]:
    times = np.arange(int(44100 * seconds)) / 44100
    return (amplitude * np.sin(2 * math.pi * frequency * times)).astype(np.float32)


@pytest.mark.parametrize("amplitude", [1.0, 0.5, 0.01])
def test_band_levels_dbfs(amplitude: float) -> None:
    levels = band_levels_dbfs([_sine(15500, amplitude)], 44100, EDGES)
    expected = 20 * math.log10(amplitude / math.sqrt(2))
    assert levels[2] == pytest.approx(expected, abs=0.5)


def test_band_levels_do_not_depend_on_chunk_boundaries() -> None:
    signal = _sine(14250, 0.3)
    whole = band_levels_dbfs([signal], 44100, EDGES)
    split = band_levels_dbfs(
        [signal[:1000], signal[1000:9001], signal[9001:]], 44100, EDGES
    )
    assert split == pytest.approx(whole)


def test_silence_and_no_frames_read_as_silent() -> None:
    silent = band_levels_dbfs([np.zeros(8192, dtype=np.float32)], 44100, EDGES)
    empty = BandAccumulator().band_levels_dbfs(44100, EDGES)
    assert (silent, empty) == ((SILENT_DBFS,) * 7, (SILENT_DBFS,) * 7)
