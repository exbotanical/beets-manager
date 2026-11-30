import signal
from typing import TYPE_CHECKING

import numpy as np
import pytest
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.scan import FolderScanner, PathPatterns
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import RecordedRunner, Recording

from beets_manager.cache.store import MeasurementCache
from beets_manager.checks.engine import CheckEngine, CheckReport
from beets_manager.checks.facts import AnalyzerRegistry, analyzer_types
from beets_manager.checks.suite import CheckSuite
from beets_manager.errors import ToolError
from tests.fakes import analyzer_context, version_recordings
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from contextlib import ExitStack
    from pathlib import Path

type Recordings = list[tuple[tuple[str, ...], Recording]]

PROBE_FLAC = b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'
PCM = np.random.default_rng(3).uniform(-0.5, 0.5, 44100).astype(np.float32).tobytes()


def _healthy(path: Path) -> Recordings:
    name = str(path)
    return [
        (("*/file", name), Recording(stdout=b"FLAC audio bitstream data\n")),
        (("*/ffprobe", name), Recording(stdout=PROBE_FLAC)),
        (("*/ffmpeg", name, "f32le"), Recording(stdout=PCM)),
        (("*/flac", "-t", name), Recording()),
    ]


def _corrupt(path: Path) -> Recordings:
    name = str(path)
    return [
        (("*/ffmpeg", name, "f32le"), Recording(returncode=234)),
        (("*/flac", "-t", name), Recording(returncode=1)),
        *_healthy(path),
    ]


def _clamd(findings: str = "", status: int = 0) -> Recordings:
    scan = Recording(returncode=status, stdout=findings.encode())
    return [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), scan),
    ]


BROKEN_FFMPEG: Recordings = [(("*/ffmpeg", "-i"), Recording(returncode=234))]


def _engine(
    tmp_path: Path,
    resources: ExitStack,
    recordings: Recordings,
    ffmpeg: str = "ffmpeg version 8.0",
) -> CheckEngine:
    runner = RecordedRunner([*version_recordings(ffmpeg=ffmpeg), *recordings])
    check = isolated_settings(tmp_path).check
    suite = CheckSuite.from_settings(check)
    kinds = analyzer_types(suite.measurements())
    return CheckEngine(
        suite=suite,
        registry=AnalyzerRegistry(kinds, analyzer_context(check, runner)),
        cache=resources.enter_context(
            MeasurementCache.open(tmp_path / "cache/checks.sqlite3")
        ),
        scanner=FolderScanner(PathPatterns(())),
        shutdown=ShutdownController(lambda _: None),
        progress=ProgressState(),
        children=ChildRegistry(),
        workers=2,
    )


def _run(engine: CheckEngine, *roots: Path) -> CheckReport:
    return engine.check(engine.scan(list(roots), PathPatterns(())))


def _lines(report: CheckReport, root: Path) -> list[str]:
    return [finding.render().replace(f"{root}/", "") for finding in report.findings]


@pytest.fixture
def album(tmp_path: Path) -> Path:
    folder = tmp_path / "album"
    folder.mkdir()
    for name, content in (("01.flac", "ok\n"), ("02.flac", "corrupt\n")):
        _ = (folder / name).write_text(content)
    return folder


def test_reuse_and_remeasure(tmp_path: Path, resources: ExitStack, album: Path) -> None:
    first = _run(
        _engine(
            tmp_path,
            resources,
            [*_healthy(album / "01.flac"), *_corrupt(album / "02.flac"), *_clamd()],
        ),
        album,
    )
    _ = (album / "01.flac").write_text("ok\nchanged\n")
    _ = (album / "02.flac").write_text("ok\n")
    second = _run(
        _engine(
            tmp_path,
            resources,
            [*BROKEN_FFMPEG, *_healthy(album / "01.flac"), *_clamd()],
        ),
        album,
    )
    assert (_lines(first, album), _lines(second, album)) == (
        [
            "02.flac: decode: ffmpeg cannot decode the file",
            "02.flac: flac: flac -t reports an error",
        ],
        ["01.flac: decode: ffmpeg cannot decode the file"],
    )


def test_measures_digest_once(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    copy = tmp_path / "copy"
    copy.mkdir()
    _ = (copy / "02.flac").write_bytes((album / "02.flac").read_bytes())
    recordings = [*_corrupt(album / "02.flac"), *_clamd()]
    report = _run(
        _engine(tmp_path, resources, recordings),
        album / "02.flac",
        copy,
        album / "02.flac",
    )
    assert (_lines(report, tmp_path), report.files, report.cache_misses) == (
        [
            "album/02.flac: decode: ffmpeg cannot decode the file",
            "album/02.flac: flac: flac -t reports an error",
            "copy/02.flac: decode: ffmpeg cannot decode the file",
            "copy/02.flac: flac: flac -t reports an error",
        ],
        2,
        5,
    )


def test_malware_permanent_audio_versioned(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    target = album / "01.flac"
    (album / "02.flac").unlink()
    virus = _clamd(f"{target}: Eicar-Test-Signature FOUND\n", status=1)
    runs = [
        _run(_engine(tmp_path, resources, [*_healthy(target), *virus]), album),
        _run(
            _engine(
                tmp_path, resources, [*BROKEN_FFMPEG, *_healthy(target), *_clamd()]
            ),
            album,
        ),
        _run(
            _engine(
                tmp_path,
                resources,
                [*BROKEN_FFMPEG, *_healthy(target), *_clamd()],
                "ffmpeg version 8.1",
            ),
            album,
        ),
    ]
    assert [_lines(report, album) for report in runs] == [
        ["01.flac: malware: Eicar-Test-Signature"],
        ["01.flac: malware: Eicar-Test-Signature"],
        [
            "01.flac: decode: ffmpeg cannot decode the file",
            "01.flac: malware: Eicar-Test-Signature",
        ],
    ]


def test_file_changed_after_scanning_is_not_cached(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    recordings = [*_healthy(album / "01.flac"), *_corrupt(album / "02.flac"), *_clamd()]
    engine = _engine(tmp_path, resources, recordings)
    files = engine.scan([album], PathPatterns(()))
    _ = (album / "01.flac").write_text("ok\n")
    _ = engine.check(files)
    again = _run(_engine(tmp_path, resources, recordings), album)
    assert (again.cache_hits, again.cache_misses) == (5, 5)


def test_drained_run_checks_nothing(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    engine = _engine(tmp_path, resources, [*_healthy(album / "01.flac"), *_clamd()])
    files = engine.scan([album], PathPatterns(()))
    engine.shutdown.receive(signal.SIGINT)
    report = engine.check(files)
    assert (report.files, report.checked, report.findings, report.interrupted) == (
        2,
        0,
        (),
        True,
    )


def test_scanner_failure_raises(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    recordings = [
        *_healthy(album / "01.flac"),
        *_corrupt(album / "02.flac"),
        *_clamd(status=2),
    ]
    with pytest.raises(ToolError):
        _ = _run(_engine(tmp_path, resources, recordings), album)
