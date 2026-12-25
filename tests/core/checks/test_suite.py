from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import Digest, FileStamp

from beets_manager.core.checks.analyzers import FileSubject
from beets_manager.core.checks.flacfile import Trailer
from beets_manager.core.checks.measurements import (
    AudioMeasurement,
    ContentMeasurement,
    FlacMeasurement,
    MalwareMeasurement,
    Measurement,
    StreamMeasurement,
)
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.workflows.console.render import finding_line
from tests.fakes import StaticFacts

if TYPE_CHECKING:
    from beets_manager.core.config.model import Settings

GENUINE = (-45.8, -46.1, -46.4, -46.7, -46.9, -47.2, -47.3)
TRANSCODED = (-46.2, -46.4, -46.8, -49.7, -102.1, -103.9, -104.7)
FLAC_STREAM = StreamMeasurement(codec="flac", sample_rate=44100, audio_streams=1)
MP3_STREAM = StreamMeasurement(codec="mp3", sample_rate=44100, audio_streams=1)
FLAC_CONTENT = ContentMeasurement(description="FLAC audio bitstream data")
MP3_CONTENT = ContentMeasurement(description="Audio file with ID3 version 2.4.0")
CLEAN = MalwareMeasurement(signature=None)


def _audio(
    *, decodable: bool = True, damaged: int = 0, bands: tuple[float, ...] | None = None
) -> AudioMeasurement:
    return AudioMeasurement(
        decodable=decodable,
        damaged_frames=damaged,
        band_levels_dbfs=bands,
        audio_key=None,
    )


def _mp3(
    audio: AudioMeasurement, malware: MalwareMeasurement = CLEAN
) -> list[Measurement]:
    return [MP3_CONTENT, MP3_STREAM, audio, malware]


FIXTURES: list[tuple[str, list[Measurement], list[str]]] = [
    (
        "01.flac",
        [
            FLAC_CONTENT,
            FLAC_STREAM,
            _audio(bands=GENUINE),
            FlacMeasurement(passed=True, trailers=()),
            CLEAN,
        ],
        [],
    ),
    (
        "02.flac",
        [
            FLAC_CONTENT,
            FLAC_STREAM,
            _audio(decodable=False),
            FlacMeasurement(passed=False, trailers=()),
            CLEAN,
        ],
        ["decode: ffmpeg cannot decode the file", "flac: flac -t reports an error"],
    ),
    (
        "03.flac",
        [
            FLAC_CONTENT,
            FLAC_STREAM,
            _audio(bands=TRANSCODED),
            FlacMeasurement(passed=True, trailers=()),
            CLEAN,
        ],
        ["transcode: 52 dB drop at 17 kHz"],
    ),
    (
        "12.flac",
        [
            FLAC_CONTENT,
            FLAC_STREAM,
            _audio(bands=GENUINE),
            FlacMeasurement(passed=True, trailers=(Trailer.APEV2, Trailer.ID3V1)),
            CLEAN,
        ],
        ["flac: flac -t skips the tags after the FLAC stream: APEv2, ID3v1"],
    ),
    (
        "13.flac",
        [
            FLAC_CONTENT,
            FLAC_STREAM,
            _audio(bands=GENUINE),
            FlacMeasurement(passed=False, trailers=(Trailer.ID3V1,)),
            CLEAN,
        ],
        [
            "flac: flac -t skips the tags after the FLAC stream: ID3v1",
            "flac: flac -t reports an error",
        ],
    ),
    ("04.mp3", _mp3(_audio()), []),
    (
        "11.wma",
        [
            ContentMeasurement(description="Microsoft ASF"),
            StreamMeasurement(codec="wmav2", sample_rate=44100, audio_streams=1),
            _audio(),
            CLEAN,
        ],
        [],
    ),
    (
        "05.mp3",
        [ContentMeasurement(description="ASCII text"), _audio(decodable=False), CLEAN],
        ["content: ASCII text"],
    ),
    (
        "06.mp3",
        _mp3(_audio(), MalwareMeasurement(signature="Eicar-Test-Signature")),
        ["malware: Eicar-Test-Signature (cannot be overridden)"],
    ),
    ("07.mp3", _mp3(_audio(damaged=1)), ["decode: 1 damaged frame (warning)"]),
    ("08.mp3", _mp3(_audio(damaged=50)), ["decode: 50 damaged frames (warning)"]),
    ("09.mp3", _mp3(_audio(damaged=51)), ["decode: 51 damaged frames"]),
    ("README", [CLEAN], ["type: neither audio nor artwork"]),
    ("setup.exe", [CLEAN], ["type: neither audio nor artwork"]),
    (
        "cover.JPG",
        [ContentMeasurement(description="JPEG image data, JFIF standard 1.01"), CLEAN],
        [],
    ),
    (
        "back.png",
        [ContentMeasurement(description="ASCII text"), CLEAN],
        ["content: ASCII text"],
    ),
    ("notes.txt", [CLEAN], []),
    ("info.nfo", [CLEAN], []),
    (
        "10.wav",
        [
            ContentMeasurement(description="RIFF (little-endian) data, WAVE audio"),
            StreamMeasurement(codec="pcm_s16le", sample_rate=22050, audio_streams=1),
            _audio(bands=TRANSCODED),
            CLEAN,
        ],
        [],
    ),
]


@pytest.mark.parametrize(("name", "measurements", "expected"), FIXTURES)
def test_findings(
    settings: Settings, name: str, measurements: list[Measurement], expected: list[str]
) -> None:
    path = Path("/downloads/album") / name
    subject = FileSubject(path, Digest(bytes(32)), FileStamp(1, 0, 0, 0))
    suite = CheckSuite.from_settings(settings.check)
    findings = suite.evaluate(subject, StaticFacts(measurements), set(), set())
    assert [finding_line(finding) for finding in findings] == [
        f"{path}: {line}" for line in expected
    ]


def test_select_and_partition(settings: Settings) -> None:
    suite = CheckSuite.from_settings(settings.check).select({"decode", "malware"})
    now, later = suite.partition(lambda model: model is MalwareMeasurement)
    assert (suite.names, now.names, later.names) == (
        ("malware", "decode"),
        ("decode",),
        ("malware",),
    )
