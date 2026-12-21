import hashlib
import os
import time
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from hypothesis import given
from hypothesis import strategies as st
from music_manager_runtime.fs import Digest, FileStamp
from music_manager_runtime.processes import FileSlice
from music_manager_runtime.testing import RecordedRunner, Recording

from beets_manager.common.errors import ToolError
from beets_manager.common.tools import Tool
from beets_manager.core.checks.analyzers import (
    CHUNKS_PER_SCAN,
    CLAMAV_DATE_FORMAT,
    AudioAnalyzer,
    ContentAnalyzer,
    FileSubject,
    FlacAnalyzer,
    MalwareAnalyzer,
    StreamAnalyzer,
    ToolAnalyzer,
    balanced_chunks,
    count_damaged_frames,
    is_lossless,
    old_signatures_notice,
    parse_clamav_findings,
)
from beets_manager.core.checks.flacfile import Trailer
from beets_manager.core.checks.measurements import (
    AudioMeasurement,
    ContentMeasurement,
    FlacMeasurement,
    MalwareMeasurement,
    Measurement,
    StreamMeasurement,
)
from tests.audio import UNSET_MD5, apev2, id3v1, id3v2, lyrics3v2, write_flac
from tests.fakes import PipedRunner, StaticFacts, analyzer_context, version_recordings
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from beets_manager.core.config.model import Settings

DAMAGED = "[aist#0:0/mp3 @ 0x5555] Error submitting packet to decoder: Invalid data"
NOW = time.mktime(time.strptime("Sat Nov 29 12:00:00 2025", CLAMAV_DATE_FORMAT))


def _subject(path: str, index: int = 0, size: int = 10) -> FileSubject:
    return FileSubject(
        Path(path), Digest(index.to_bytes(32)), FileStamp(size, 0, index, 1)
    )


def _runner(*recordings: tuple[tuple[str, ...], Recording]) -> RecordedRunner:
    return RecordedRunner([*recordings, *version_recordings()])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("01.flac", "flac"),
        ("cover.JPG", "jpg"),
        ("README", ""),
        (".hidden", "hidden"),
        ("archive.tar.gz", "gz"),
    ],
)
def test_extension(name: str, expected: str) -> None:
    assert _subject(f"/music/a.b/{name}").extension == expected


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        ("", 0),
        ("\n\n", 0),
        ("[png @ 0x5555] Invalid PNG signature 0xFFD8FFE000104A46.\n", 0),
        ("[mjpeg @ 0x1] unable to decode APP fields\n[gif @ 0x2] bad\n", 0),
        (f"{DAMAGED}\n", 1),
        (f"{DAMAGED}\n" * 51, 51),
        (f"[png @ 0x1] bad\n{DAMAGED}\nother decoder line\n", 1),
        ("[mp3float @ 0x1] invalid block type\nheader missing\n", 2),
    ],
)
def test_count_damaged_frames(stderr: str, expected: int) -> None:
    assert count_damaged_frames(stderr.encode()) == expected


@pytest.mark.parametrize(
    ("codec", "expected"),
    [
        ("flac", True),
        ("pcm_s16le", True),
        ("alac", True),
        ("mp3", False),
        (None, False),
    ],
)
def test_is_lossless(*, codec: str | None, expected: bool) -> None:
    assert is_lossless(codec, ("flac", "alac", "pcm_*")) is expected


def test_content_analyzer_reads_the_description(settings: Settings) -> None:
    runner = _runner((("*/file", "/a/01.mp3"), Recording(stdout=b"ASCII text\n")))
    measured = ContentAnalyzer(analyzer_context(settings.check, runner)).measure(
        _subject("/a/01.mp3"), StaticFacts(())
    )
    assert measured == ContentMeasurement(description="ASCII text")


def test_content_analyzer_raises_when_file_fails(settings: Settings) -> None:
    runner = _runner((("*/file", "/a/01.mp3"), Recording(returncode=1)))
    analyzer = ContentAnalyzer(analyzer_context(settings.check, runner))
    with pytest.raises(ToolError):
        _ = analyzer.measure(_subject("/a/01.mp3"), StaticFacts(()))


@pytest.mark.parametrize(
    ("recording", "expected"),
    [
        (
            Recording(
                stdout=b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'
            ),
            StreamMeasurement(codec="flac", sample_rate=44100, audio_streams=1),
        ),
        (
            Recording(
                stdout=b'{"streams": [{"codec_name": "mp3"}, {"codec_name": "aac"}]}'
            ),
            StreamMeasurement(codec="mp3", sample_rate=None, audio_streams=2),
        ),
        (
            Recording(stdout=b"{}"),
            StreamMeasurement(codec=None, sample_rate=None, audio_streams=0),
        ),
        (
            Recording(returncode=1),
            StreamMeasurement(codec=None, sample_rate=None, audio_streams=0),
        ),
    ],
)
def test_stream_analyzer(
    settings: Settings, recording: Recording, expected: StreamMeasurement
) -> None:
    runner = _runner((("*/ffprobe", "/a/01.flac"), recording))
    measured = StreamAnalyzer(analyzer_context(settings.check, runner)).measure(
        _subject("/a/01.flac"), StaticFacts(())
    )
    assert measured == expected


def _pcm(seconds: float = 1.0) -> bytes:
    noise = np.random.default_rng(7).uniform(-0.5, 0.5, int(44100 * seconds))
    return noise.astype(np.float32).tobytes()


LOSSLESS = StreamMeasurement(codec="flac", sample_rate=44100, audio_streams=1)
LOSSY = StreamMeasurement(codec="mp3", sample_rate=44100, audio_streams=1)


@pytest.mark.parametrize(
    ("stream", "recording", "expected"),
    [
        (LOSSLESS, ("f32le", Recording(stdout=_pcm())), (True, 0, 7)),
        (LOSSLESS, ("f32le", Recording(returncode=234)), (False, 0, None)),
        (LOSSY, ("hash", Recording(stderr=f"{DAMAGED}\n".encode())), (True, 1, None)),
        (LOSSY, ("hash", Recording(returncode=69, stderr=b"x\n")), (False, 0, None)),
    ],
)
def test_audio_analyzer(
    settings: Settings,
    stream: StreamMeasurement,
    recording: tuple[str, Recording],
    expected: tuple[bool, int, int | None],
) -> None:
    output, answer = recording
    runner = _runner((("*/ffmpeg", "/a/01.flac", output), answer))
    measured = AudioAnalyzer(analyzer_context(settings.check, runner)).measure(
        _subject("/a/01.flac"), StaticFacts((stream,))
    )
    bands = measured.band_levels_dbfs
    observed = (measured.decodable, measured.damaged_frames, bands and len(bands))
    assert observed == expected


PCM_HASH = "ab" * 32
STREAMINFO_MD5 = bytes(range(1, 17))


@pytest.mark.parametrize(
    ("source", "recording", "expected"),
    [
        (
            (LOSSLESS, STREAMINFO_MD5, b""),
            Recording(),
            f"flac-md5 {STREAMINFO_MD5.hex()}",
        ),
        (
            (LOSSLESS, STREAMINFO_MD5, id3v2()),
            Recording(),
            f"flac-md5 {STREAMINFO_MD5.hex()}",
        ),
        (
            (LOSSLESS, UNSET_MD5, b""),
            Recording(stdout=b"pcm!"),
            f"pcm-sha256 {hashlib.sha256(b'pcm!').hexdigest()}",
        ),
        (
            (LOSSY, UNSET_MD5, b""),
            Recording(stdout=f"SHA256={PCM_HASH}\n".encode()),
            f"pcm-sha256 {PCM_HASH}",
        ),
        ((LOSSY, UNSET_MD5, b""), Recording(returncode=69), None),
    ],
    ids=[
        "streaminfo-md5",
        "streaminfo-md5-after-id3v2",
        "unset-md5-hashes-the-pcm",
        "lossy-hash",
        "undecodable",
    ],
)
def test_the_audio_key_is_the_streaminfo_md5_else_the_decoded_pcm(
    settings: Settings,
    tmp_path: Path,
    source: tuple[StreamMeasurement, bytes, bytes],
    recording: Recording,
    expected: str | None,
) -> None:
    stream, md5, prefix = source
    path = tmp_path / "01.flac"
    write_flac(path, {"TITLE": "One"}, md5=md5)
    _ = path.write_bytes(prefix + path.read_bytes())
    runner = _runner((("*/ffmpeg", str(path)), recording))
    measured = AudioAnalyzer(analyzer_context(settings.check, runner)).measure(
        _subject(str(path)), StaticFacts((stream,))
    )
    assert measured.audio_key == expected


@pytest.mark.parametrize(
    ("suffix", "returncode", "expected"),
    [
        (b"", 0, FlacMeasurement(passed=True, trailers=())),
        (b"", 1, FlacMeasurement(passed=False, trailers=())),
        (id3v1(), 0, FlacMeasurement(passed=True, trailers=(Trailer.ID3V1,))),
        (
            apev2() + lyrics3v2() + id3v1(),
            1,
            FlacMeasurement(
                passed=False,
                trailers=(Trailer.APEV2, Trailer.LYRICS3V2, Trailer.ID3V1),
            ),
        ),
    ],
    ids=["passes", "fails", "id3v1-passes", "three-trailers-fail"],
)
def test_flac_analyzer_pipes_the_stream_without_its_trailers_to_one_flac_test(
    settings: Settings,
    tmp_path: Path,
    suffix: bytes,
    returncode: int,
    expected: FlacMeasurement,
) -> None:
    path = tmp_path / "01.flac"
    write_flac(path, {"TITLE": "One"})
    stream = len(path.read_bytes())
    _ = path.write_bytes(path.read_bytes() + suffix)
    test = Recording(returncode=returncode)
    runner = PipedRunner([(("*/flac", "-t"), test), *version_recordings()])
    measured = FlacAnalyzer(analyzer_context(settings.check, runner)).measure(
        _subject(str(path)), StaticFacts(())
    )
    tests = [(argv[1:], stdin) for argv, stdin in runner.commands if "-t" in argv]
    assert (measured, tests) == (
        expected,
        [(("-t", "-s", "-"), FileSlice(path, stream))],
    )


def test_versions_follow_tool_versions_except_malware(settings: Settings) -> None:
    def versions(ffmpeg: str) -> tuple[str, str, str]:
        context = analyzer_context(
            settings.check, RecordedRunner(version_recordings(ffmpeg=ffmpeg))
        )
        return (
            AudioAnalyzer(context).version(),
            FlacAnalyzer(context).version(),
            MalwareAnalyzer(context).version(),
        )

    first, second = versions("ffmpeg version 8.0"), versions("ffmpeg version 8.1")
    assert (first[0] != second[0], first[1:] == second[1:], first[2]) == (
        True,
        True,
        "malware",
    )


# Each tool's version output, keyed by the option that 1267dc1 ran.
RELEASED_VERSION_OUTPUT = [
    (
        ("*/file", "--version"),
        Recording(stdout=b"file-5.46\xff\r\nmagic file from /usr/share/misc/magic\n"),
    ),
    (
        ("*/ffprobe", "-version"),
        Recording(stdout=b"ffprobe version 8.0 Copyright (c) 2007-2025\nbuilt\n"),
    ),
    (
        ("*/ffmpeg", "-version"),
        Recording(stdout=b"ffmpeg version 8.0 Copyright (c) 2000-2025\nbuilt\n"),
    ),
    (("*/flac", "--version"), Recording(stdout=b"flac 1.5.0")),
]


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (ContentAnalyzer, "1:15527ac92c99c45c"),
        (StreamAnalyzer, "1:0eae5a5cf8810c07"),
        (AudioAnalyzer, "3:ce3792b5affe1577"),
        (FlacAnalyzer, "2:5901835c45e1eda3"),
    ],
)
def test_version_digests_equal_those_that_1267dc1_computed(
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    kind: type[ToolAnalyzer[Measurement]],
    expected: str,
) -> None:
    # 1267dc1 computed the audio version with this numpy version and the defaults.
    monkeypatch.setattr(np, "__version__", "2.0.0")
    runner = RecordedRunner([*RELEASED_VERSION_OUTPUT, *version_recordings()])
    assert kind(analyzer_context(settings.check, runner)).version() == expected


def test_version_raises_when_the_tool_fails(settings: Settings) -> None:
    runner = RecordedRunner(
        [(("*/flac", "--version"), Recording(returncode=1)), *version_recordings()]
    )
    with pytest.raises(ToolError):
        _ = FlacAnalyzer(analyzer_context(settings.check, runner)).version()


def _clam(
    ping: int, output: bytes, *, status: int = 1, date: str = "Fri Nov 28 22:26:59 2025"
) -> RecordedRunner:
    finding = Recording(returncode=status, stdout=output)
    return RecordedRunner(
        [
            (("*/clamdscan", "--ping"), Recording(returncode=ping)),
            (("*/clamdscan", "--file-list=*"), finding),
            (
                ("*/clamscan", "--version"),
                Recording(stdout=f"ClamAV 1.5.4/1/{date}\n".encode()),
            ),
            (("*/clamscan", "--file-list=*"), finding),
            *version_recordings(),
        ]
    )


@pytest.mark.parametrize(
    ("ping", "scanner", "notices"),
    [
        (0, "clamdscan", []),
        (
            1,
            "clamscan",
            ["clamd does not answer, so clamscan scans the files one at a time"],
        ),
    ],
)
def test_scanner_choice(
    settings: Settings, ping: int, scanner: str, notices: list[str]
) -> None:
    output = f"/a/01.flac: {scanner}-Signature FOUND\n".encode()
    seen: list[str] = []
    context = analyzer_context(
        settings.check, _clam(ping, output), seen, clock=lambda: NOW
    )
    analyzer = MalwareAnalyzer(context)
    measured = analyzer.measure_many(
        [_subject("/a/01.flac"), _subject("/a/02.flac", 1)]
    )
    signatures = [measurement.signature for measurement in measured.values()]
    assert (signatures, seen, analyzer.reserved_cores()) == (
        [f"{scanner}-Signature", None],
        notices,
        int(scanner == "clamscan"),
    )


@pytest.mark.parametrize(
    ("ping", "workers", "files", "expected"),
    [
        (0, 12, 200, (3, 3 * CHUNKS_PER_SCAN)),
        (0, 2, 200, (2, 2 * CHUNKS_PER_SCAN)),
        (0, 12, 5, (3, 5)),
        (1, 12, 200, (1, 1)),
    ],
)
def test_plan_runs_clamdscan_in_parallel_and_clamscan_once(
    tmp_path: Path,
    ping: int,
    workers: int,
    files: int,
    expected: tuple[int, int],
) -> None:
    check = isolated_settings(tmp_path, "check.malware_parallel_scans = 3").check
    analyzer = MalwareAnalyzer(analyzer_context(check, _clam(ping, b"")))
    subjects = [_subject(f"/a/{index}.flac", index) for index in range(files)]
    plan = analyzer.plan(subjects, workers)
    assert (plan.concurrency, len(plan.chunks)) == expected


@given(
    sizes=st.lists(st.integers(min_value=0, max_value=10**9), max_size=60),
    count=st.integers(min_value=1, max_value=20),
)
def test_balanced_chunks_split_the_files_by_size(sizes: list[int], count: int) -> None:
    subjects = [
        _subject(f"/a/{index}.flac", index, size) for index, size in enumerate(sizes)
    ]
    chunks = balanced_chunks(subjects, count)
    totals = [sum(subject.size for subject in chunk) for chunk in chunks]
    # The totals of any two chunks differ by at most the largest file's size.
    spread = max(totals, default=0) - min(totals, default=0)
    assert (
        sorted(subject.digest for chunk in chunks for subject in chunk),
        len(chunks),
        all(chunks),
        spread <= max(sizes, default=0),
    ) == (
        sorted(subject.digest for subject in subjects),
        min(count, len(sizes)),
        True,
        True,
    )


def test_newline_paths_are_passed_as_arguments(settings: Settings) -> None:
    path = "/a/odd\nname.flac"
    runner = RecordedRunner(
        [
            (("*/clamscan", "--version"), Recording(stdout=b"ClamAV 1.5.4\n")),
            (
                ("*/clamscan", "--file-list=*", "--", path),
                Recording(
                    returncode=1, stdout=f"{path}: Odd-Signature FOUND\n".encode()
                ),
            ),
        ]
    )
    context = analyzer_context(settings.check, runner, tools=[Tool.CLAMSCAN])
    analyzer = MalwareAnalyzer(context)
    measured = analyzer.measure(_subject(path), StaticFacts(()))
    assert measured == MalwareMeasurement(signature="Odd-Signature")


def test_a_path_that_is_not_utf_8_is_listed_as_its_bytes(settings: Settings) -> None:
    runner = RecordedRunner(
        [
            (("*/clamscan", "--version"), Recording(stdout=b"ClamAV 1.5.4\n")),
            (
                ("*/clamscan", "--file-list=*"),
                Recording(
                    returncode=1, stdout=b"/a/caf\xe9.flac: Odd-Signature FOUND\n"
                ),
            ),
        ]
    )
    context = analyzer_context(settings.check, runner, tools=[Tool.CLAMSCAN])
    analyzer = MalwareAnalyzer(context)
    subject = _subject(os.fsdecode(b"/a/caf\xe9.flac"))
    measured = analyzer.measure(subject, StaticFacts(()))
    assert measured == MalwareMeasurement(signature="Odd-Signature")


def test_scanner_error_raises(settings: Settings) -> None:
    analyzer = MalwareAnalyzer(
        analyzer_context(settings.check, _clam(0, b"", status=2))
    )
    with pytest.raises(ToolError):
        _ = analyzer.measure_many([_subject("/a/01.flac")])


@pytest.mark.parametrize(
    ("date", "notices"),
    [
        ("Wed Nov 26 12:00:00 2025", []),
        ("not a date", []),
        (
            "Mon Nov 17 00:00:00 2025",
            ["the ClamAV signatures are 12 days old; run sudo freshclam"],
        ),
    ],
)
def test_signature_age_notice(
    settings: Settings, date: str, notices: list[str]
) -> None:
    seen: list[str] = []
    context = analyzer_context(
        settings.check, _clam(0, b"", date=date), seen, clock=lambda: NOW
    )
    _ = MalwareAnalyzer(context).measure_many([_subject("/a/01.flac")])
    assert seen == notices


def test_the_signature_notice_reads_the_inspected_version_once(
    settings: Settings,
) -> None:
    seen: list[str] = []
    old = _clam(0, b"", date="Mon Nov 17 00:00:00 2025")
    context = analyzer_context(settings.check, old, seen, clock=lambda: NOW)
    # The scans answer no version command, so running one again raises LookupError.
    scans = RecordedRunner(
        [
            (("*/clamdscan", "--ping"), Recording()),
            (("*/clamdscan", "--file-list=*"), Recording(returncode=1)),
        ]
    )
    analyzer = MalwareAnalyzer(replace(context, runner=scans))
    for index in range(2):
        _ = analyzer.measure_many([_subject("/a/01.flac", index)])
    assert seen == [old_signatures_notice(12)]


@pytest.mark.parametrize(
    ("output", "paths", "expected"),
    [
        ("/a/x.flac: Sig FOUND\n", ["/a/x.flac", "/a/y.flac"], {"/a/x.flac": "Sig"}),
        (
            "/a/x: b.flac: Inner FOUND\n/a/x: Outer FOUND\n",
            ["/a/x", "/a/x: b.flac"],
            {"/a/x: b.flac": "Inner", "/a/x": "Outer"},
        ),
        ("/a/n\nl.flac: Sig FOUND\n", ["/a/n\nl.flac"], {"/a/n\nl.flac": "Sig"}),
        ("/a/x.flac: Sig\n", ["/a/x.flac"], {}),
        ("", ["/a/x.flac"], {}),
    ],
)
def test_parse_clamav_findings(
    output: str, paths: list[str], expected: dict[str, str]
) -> None:
    assert parse_clamav_findings(output, paths) == expected


def test_audio_measurement_survives_the_cache_roundtrip() -> None:
    measurement = AudioMeasurement(
        decodable=True,
        damaged_frames=0,
        band_levels_dbfs=(-200.0, -45.5),
        audio_key=f"flac-md5 {STREAMINFO_MD5.hex()}",
    )
    reloaded = AudioMeasurement.model_validate_json(measurement.model_dump_json())
    assert reloaded == measurement
