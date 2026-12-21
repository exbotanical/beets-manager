from typing import ClassVar

from pydantic import BaseModel, ConfigDict

from beets_manager.core.checks.flacfile import Trailer


class Measurement(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class ContentMeasurement(Measurement):
    description: str


class StreamMeasurement(Measurement):
    codec: str | None
    sample_rate: int | None
    audio_streams: int


class AudioMeasurement(Measurement):
    """What decoding the audio found, and the key of the decoded audio.

    ``audio_key`` names the audio apart from the tags: a FLAC file's STREAMINFO
    MD5, or the SHA-256 of the PCM that the decode produced; None when neither
    exists.
    """

    decodable: bool
    damaged_frames: int
    band_levels_dbfs: tuple[float, ...] | None
    audio_key: str | None


class FlacMeasurement(Measurement):
    """Whether flac -t passed the FLAC stream, and the tags after the stream."""

    passed: bool
    trailers: tuple[Trailer, ...]


# The malware analyzer's name, and also its version, so that its results never expire.
MALWARE_ANALYZER = "malware"


class MalwareMeasurement(Measurement):
    signature: str | None
