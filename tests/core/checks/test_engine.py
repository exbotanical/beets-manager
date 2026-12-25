import signal
import threading
from contextlib import nullcontext
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np
import pytest
from music_manager_runtime.processes import ChildRegistry, StreamedCommand
from music_manager_runtime.progress import ProgressSnapshot, ProgressState
from music_manager_runtime.scan import FolderScanner, PathPatterns
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import Recording

from beets_manager.common.errors import ToolError
from beets_manager.core.cache.store import MeasurementCache
from beets_manager.core.checks.engine import SCANNING, CheckEngine, CheckReport
from beets_manager.core.checks.facts import AnalyzerRegistry, analyzer_types
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.workflows.console.render import finding_line
from tests.fakes import PipedRunner, analyzer_context, piped, version_recordings
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from contextlib import ExitStack
    from pathlib import PurePath
    from typing import BinaryIO

    from music_manager_runtime.processes import FileSlice

type Recordings = list[tuple[tuple[str, ...], Recording]]

PROBE_FLAC = b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'
PCM = np.random.default_rng(3).uniform(-0.5, 0.5, 44100).astype(np.float32).tobytes()


def _healthy(path: Path) -> Recordings:
    name = str(path)
    return [
        (("*/file", name), Recording(stdout=b"FLAC audio bitstream data\n")),
        (("*/ffprobe", name), Recording(stdout=PROBE_FLAC)),
        (("*/ffmpeg", name, "f32le"), Recording(stdout=PCM)),
        (("*/flac", "-t", piped(name)), Recording()),
    ]


def _corrupt(path: Path) -> Recordings:
    name = str(path)
    return [
        (("*/ffmpeg", name, "f32le"), Recording(returncode=234)),
        (("*/flac", "-t", piped(name)), Recording(returncode=1)),
        *_healthy(path),
    ]


def _clamd(findings: str = "", status: int = 0) -> Recordings:
    scan = Recording(returncode=status, stdout=findings.encode())
    return [
        (("*/clamdscan", "--ping"), Recording()),
        (("*/clamdscan", "--file-list=*"), scan),
    ]


BROKEN_FFMPEG: Recordings = [(("*/ffmpeg", "-i"), Recording(returncode=234))]
WAIT_SECONDS = 10


class _FakeClamAV:
    """Answers each clamdscan or clamscan scan with a finding per infected file.

    The first ``together`` clamdscan scans wait until all of them run, and each scan
    calls ``on_scan`` with its index before it answers.
    """

    def __init__(
        self,
        infected: frozenset[str],
        *,
        clamd: bool = True,
        together: int = 1,
        on_scan: Callable[[int], None] = lambda _: None,
    ) -> None:
        self._infected: frozenset[str] = infected
        self._together: threading.Barrier = threading.Barrier(together)
        self._on_scan: Callable[[int], None] = on_scan
        self._runner: PipedRunner = PipedRunner(
            [
                (("*/clamdscan", "--ping"), Recording(returncode=int(not clamd))),
                *version_recordings(),
            ]
        )
        self._lock: threading.Lock = threading.Lock()
        self._scans: int = 0
        self._running: int = 0
        self.most_running: int = 0

    def stream[T](
        self,
        argv: Sequence[str],
        consume: Callable[[BinaryIO], T],
        *,
        stdin: FileSlice | None = None,
    ) -> StreamedCommand[T]:
        listing = next((a for a in argv if a.startswith("--file-list=")), None)
        if listing is None:
            return self._runner.stream(argv, consume, stdin=stdin)
        with self._lock:
            index = self._scans
            self._scans += 1
            self._running += 1
            self.most_running = max(self.most_running, self._running)
        if index < self._together.parties and argv[0].endswith("/clamdscan"):
            _ = self._together.wait(WAIT_SECONDS)
        self._on_scan(index)
        paths = Path(listing.removeprefix("--file-list=")).read_text().splitlines()
        if "--" in argv:
            paths.extend(argv[argv.index("--") + 1 :])
        found = [path for path in paths if path in self._infected]
        output = "".join(f"{path}: Test-Signature FOUND\n" for path in found)
        with self._lock:
            self._running -= 1
        value = consume(BytesIO(output.encode()))
        return StreamedCommand(tuple(argv), int(bool(found)), b"", value)


class _ProgressProbe:
    """Records progress as ProgressState does, and waits for files to finish."""

    def __init__(self) -> None:
        self._state: ProgressState = ProgressState()
        self._changed: threading.Condition = threading.Condition()

    def begin(
        self, phase: str, files: int, total_bytes: int, unit: str = "files"
    ) -> None:
        self._state.begin(phase, files, total_bytes, unit)

    def started(self, path: PurePath) -> None:
        self._state.started(path)

    def flushed(self, nbytes: int) -> None:
        self._state.flushed(nbytes)

    def finished(self, path: PurePath) -> None:
        self._state.finished(path)
        with self._changed:
            self._changed.notify_all()

    def end(self) -> None:
        self._state.end()

    def scanned(self, files: int) -> ProgressSnapshot:
        """Return the progress once ``files`` files are scanned, or at a timeout."""
        with self._changed:
            _ = self._changed.wait_for(
                lambda: self._scanned_files() >= files, WAIT_SECONDS
            )
        return self._state.snapshot()

    def _scanned_files(self) -> int:
        snapshot = self._state.snapshot()
        return snapshot.files_done if snapshot.phase == SCANNING else 0


class _CountingSlots:
    """Slots of a semaphore that count their holders, and the most at once."""

    def __init__(self, slots: int) -> None:
        self._slots: threading.BoundedSemaphore = threading.BoundedSemaphore(slots)
        self._lock: threading.Lock = threading.Lock()
        self.holders: int = 0
        self.peak: int = 0
        self.entered: int = 0

    def __enter__(self) -> None:
        _ = self._slots.acquire()
        with self._lock:
            self.holders += 1
            self.entered += 1
            self.peak = max(self.peak, self.holders)

    def __exit__(self, *_exc: object) -> None:
        with self._lock:
            self.holders -= 1
        self._slots.release()


def _engine(
    tmp_path: Path,
    resources: ExitStack,
    recordings: Recordings,
    ffmpeg: str = "ffmpeg version 8.0",
    file_slots: _CountingSlots | None = None,
) -> CheckEngine:
    runner = PipedRunner([*version_recordings(ffmpeg=ffmpeg), *recordings])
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
        file_slots=nullcontext() if file_slots is None else file_slots,
    )


def _malware_engine(
    directory: Path,
    resources: ExitStack,
    runner: _FakeClamAV,
    *,
    scans: int,
    progress: _ProgressProbe | None = None,
) -> CheckEngine:
    directory.mkdir(exist_ok=True)
    check = isolated_settings(
        directory, f"check.malware_parallel_scans = {scans}"
    ).check
    suite = CheckSuite.from_settings(check).select({"malware"})
    return CheckEngine(
        suite=suite,
        registry=AnalyzerRegistry(
            analyzer_types(suite.measurements()), analyzer_context(check, runner)
        ),
        cache=resources.enter_context(
            MeasurementCache.open(directory / "cache/checks.sqlite3")
        ),
        scanner=FolderScanner(PathPatterns(())),
        shutdown=ShutdownController(lambda _: None),
        progress=progress or ProgressState(),
        children=ChildRegistry(),
        workers=4,
    )


def _files(folder: Path, names: Sequence[str]) -> Path:
    # Each file is larger than the next, so that the largest-first chunks follow
    # ``names``.
    folder.mkdir()
    for index, name in enumerate(names):
        _ = (folder / name).write_bytes(b"x" * 10 * (len(names) - index))
    return folder


def _run(engine: CheckEngine, *roots: Path) -> CheckReport:
    return engine.check(engine.scan(list(roots), PathPatterns(())))


def _lines(report: CheckReport, root: Path) -> list[str]:
    return [finding_line(f).replace(f"{root}/", "") for f in report.findings]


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


def test_each_file_task_holds_a_slot_of_the_shared_semaphore(
    tmp_path: Path, resources: ExitStack, album: Path
) -> None:
    slots = _CountingSlots(1)
    recordings = [*_healthy(album / "01.flac"), *_corrupt(album / "02.flac"), *_clamd()]
    report = _run(_engine(tmp_path, resources, recordings, file_slots=slots), album)
    # Two hashes, two checked files, and the two chunks of the malware scan.
    assert (slots.entered, slots.peak, report.files) == (6, 1, 2)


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
        ["01.flac: malware: Eicar-Test-Signature (cannot be overridden)"],
        ["01.flac: malware: Eicar-Test-Signature (cannot be overridden)"],
        [
            "01.flac: decode: ffmpeg cannot decode the file",
            "01.flac: malware: Eicar-Test-Signature (cannot be overridden)",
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


def test_parallel_clamdscan_scans_find_what_one_clamscan_finds(
    tmp_path: Path, resources: ExitStack
) -> None:
    names = ["01.flac", "01.flac: b.flac", "odd\nname.flac", "02.flac", "03.flac"]
    album = _files(tmp_path / "album", names)
    infected = frozenset(str(album / name) for name in names[1:3])
    clamd = _FakeClamAV(infected, together=3)
    clamscan = _FakeClamAV(infected, clamd=False)
    reports = [
        _run(_malware_engine(tmp_path / "clamd", resources, clamd, scans=3), album),
        _run(_malware_engine(tmp_path / "one", resources, clamscan, scans=3), album),
    ]
    lines = [_lines(report, album) for report in reports]
    assert (lines[0], clamd.most_running, lines[1], len(lines[1])) == (
        lines[1],
        3,
        lines[1],
        2,
    )


def test_scan_progress_advances_as_each_chunk_finishes(
    tmp_path: Path, resources: ExitStack
) -> None:
    album = _files(tmp_path / "album", ["01.flac", "02.flac", "03.flac"])
    progress = _ProgressProbe()
    seen: list[tuple[int, int]] = []

    def wait_for_the_last_chunk(index: int) -> None:
        if index:
            snapshot = progress.scanned(index)
            seen.append((snapshot.files_done, snapshot.bytes_done))

    runner = _FakeClamAV(frozenset(), on_scan=wait_for_the_last_chunk)
    engine = _malware_engine(tmp_path, resources, runner, scans=1, progress=progress)
    _ = _run(engine, album)
    assert seen == [(1, 30), (2, 50)]


@pytest.mark.parametrize("signals", [1, 2])
def test_a_stopped_scan_keeps_the_chunks_it_finished(
    tmp_path: Path, resources: ExitStack, signals: int
) -> None:
    album = _files(tmp_path / "album", ["big.flac", "small.flac"])
    infected = frozenset({str(album / "big.flac")})

    def stop(index: int) -> None:
        if index == 0:
            for _ in range(signals):
                engine.shutdown.receive(signal.SIGINT)

    runner = _FakeClamAV(infected, on_scan=stop)
    engine = _malware_engine(tmp_path, resources, runner, scans=1)
    stopped = _run(engine, album)
    again = _malware_engine(tmp_path, resources, _FakeClamAV(infected), scans=1)
    resumed = _run(again, album)
    assert (
        stopped.interrupted,
        resumed.cache_hits,
        resumed.cache_misses,
        _lines(resumed, album),
    ) == (True, 1, 1, ["big.flac: malware: Test-Signature (cannot be overridden)"])
