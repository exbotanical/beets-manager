from typing import ClassVar

from pydantic import BaseModel, ConfigDict


class Measurement(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="forbid")


class ContentMeasurement(Measurement):
    description: str


class StreamMeasurement(Measurement):
    codec: str | None
    sample_rate: int | None
    audio_streams: int


class AudioMeasurement(Measurement):
    decodable: bool
    damaged_frames: int
    band_levels_dbfs: tuple[float, ...] | None


class FlacMeasurement(Measurement):
    passed: bool


# The malware analyzer's name, and also its version, so that its results never expire.
MALWARE_ANALYZER = "malware"


class MalwareMeasurement(Measurement):
    signature: str | None
