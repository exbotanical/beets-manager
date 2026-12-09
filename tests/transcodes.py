from enum import StrEnum
from typing import TYPE_CHECKING

import numpy as np
from music_manager_runtime.testing import Recording

if TYPE_CHECKING:
    from pathlib import Path

SAMPLE_RATE = 44100
SAMPLES = 16384
CUTOFF_HZ = 16000
PROBE_WAV = b'{"streams": [{"codec_name": "pcm_s16le", "sample_rate": "44100"}]}'


class Verdict(StrEnum):
    PASSED = "passed"
    WARNED = "warned"
    FAILED = "failed"


# (transcode_max_share, N measured lossless files, C of them with a cutoff).
type ShareCase = tuple[float, int, int, Verdict]

SHARE_CASES: list[ShareCase] = [
    (0.10, 10, 0, Verdict.PASSED),
    (0.10, 5, 1, Verdict.FAILED),
    (0.10, 10, 1, Verdict.WARNED),
    (0.10, 10, 2, Verdict.FAILED),
    (0.10, 20, 2, Verdict.WARNED),
    (0.10, 20, 3, Verdict.FAILED),
    (0.15, 20, 3, Verdict.WARNED),
    (0.15, 20, 4, Verdict.FAILED),
    (0.10, 1, 1, Verdict.FAILED),
    (0.0, 10, 1, Verdict.FAILED),
    (0.29, 100, 29, Verdict.WARNED),
    (0.29, 100, 30, Verdict.FAILED),
]
SHARE_IDS = [f"{ratio}-{n}-{c}" for ratio, n, c, _ in SHARE_CASES]


def noise_pcm(*, cutoff: bool) -> bytes:
    """Return mono float32 white noise, without its band above 16 kHz if ``cutoff``."""
    samples = np.random.default_rng(7).uniform(-0.5, 0.5, SAMPLES)
    if cutoff:
        spectrum = np.fft.rfft(samples)
        spectrum[np.fft.rfftfreq(SAMPLES, 1 / SAMPLE_RATE) >= CUTOFF_HZ] = 0
        samples = np.fft.irfft(spectrum, SAMPLES)
    return samples.astype(np.float32).tobytes()


GENUINE_PCM = noise_pcm(cutoff=False)
CUTOFF_PCM = noise_pcm(cutoff=True)


def lossless_files(
    folder: Path, files: int, cutoffs: int
) -> list[tuple[tuple[str, ...], Recording]]:
    """Write ``files`` WAV files, the first ``cutoffs`` of them with a cutoff.

    Return the recordings of the content, stream, and audio measurements.
    """
    folder.mkdir(parents=True, exist_ok=True)
    recordings: list[tuple[tuple[str, ...], Recording]] = []
    for number in range(1, files + 1):
        path = folder / f"{number:03}.wav"
        _ = path.write_text(f"{number}\n")
        pcm = CUTOFF_PCM if number <= cutoffs else GENUINE_PCM
        recordings += [
            (("*/file", str(path)), Recording(stdout=b"RIFF data, WAVE audio\n")),
            (("*/ffprobe", str(path)), Recording(stdout=PROBE_WAV)),
            (("*/ffmpeg", str(path), "f32le"), Recording(stdout=pcm)),
        ]
    return recordings
