import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, BinaryIO

import pytest
from music_manager_runtime.priority import worker_count
from music_manager_runtime.processes import (
    ChildRegistry,
    SubprocessRunner,
    ToolSet,
    capture,
)
from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.common.dirs import BeetsManagerDirs
from beets_manager.common.tools import Tool
from beets_manager.core.checks.analyzers import PCM_OUTPUT, decode_argv
from beets_manager.core.checks.engine import QUEUED_TASKS_PER_WORKER
from beets_manager.core.checks.facts import analyzer_types, required_tools
from beets_manager.core.checks.spectrum import CHUNK_BYTES
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.engines import check_engine
from tests.core.discs.fakes import UnreachableDiscDatabases
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path

    from pytest_benchmark.fixture import BenchmarkFixture

    from beets_manager.core.config.model import Settings

# The checks whose tools every development machine has; flac and ClamAV are optional.
BENCHED_CHECKS = frozenset({"content", "decode", "transcode"})
FILES_PER_WORKER = 2
TRACK_SECONDS = 180
BASE_FREQUENCY_HZ = 220
ROUNDS = 5
WARMUP_ROUNDS = 1


@dataclass(frozen=True, slots=True)
class Case:
    run: Callable[[], object]
    # Runs before each round, so that every round measures the same work.
    reset: Callable[[], None] | None = None


@dataclass(frozen=True, slots=True)
class Tracks:
    paths: list[Path]
    # The worker count of the parallel cases; paths has FILES_PER_WORKER per worker.
    workers: int


type CaseFactory = Callable[[Path, Sequence[Path], int], AbstractContextManager[Case]]


def _settings(state: Path, workers: int) -> Settings:
    return isolated_settings(state, f"resources.workers = {workers}")


def _suite(settings: Settings) -> CheckSuite:
    return CheckSuite.from_settings(settings.check).select(BENCHED_CHECKS)


@pytest.fixture(scope="session")
def tracks(tmp_path_factory: pytest.TempPathFactory) -> Tracks:
    settings = isolated_settings(tmp_path_factory.mktemp("settings"))
    kinds = analyzer_types(_suite(settings).measurements())
    if missing := sorted(t for t in required_tools(kinds) if shutil.which(t) is None):
        pytest.skip(f"not installed: {', '.join(missing)}")
    ffmpeg = ToolSet[Tool].resolve([Tool.FFMPEG]).path(Tool.FFMPEG)
    runner = SubprocessRunner(ChildRegistry())
    folder = tmp_path_factory.mktemp("tracks")
    workers = worker_count(settings.resources)
    paths = [folder / f"{index:03}.flac" for index in range(FILES_PER_WORKER * workers)]
    for index, path in enumerate(paths):
        # A distinct tone per file, so that no two files share a content digest.
        tone = f"sine=frequency={BASE_FREQUENCY_HZ + index}:duration={TRACK_SECONDS}"
        argv = [ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i", tone]
        result = capture(runner, [*argv, "-ac", "2", str(path)])
        if result.returncode != 0:
            raise RuntimeError(result.stderr)
    return Tracks(paths, workers)


@contextmanager
def _engine_case(state: Path, paths: Sequence[Path], workers: int) -> Generator[Case]:
    settings = _settings(state, workers)
    children = ChildRegistry()
    context = AppContext(
        settings=settings,
        dirs=BeetsManagerDirs(state, state, state, state, state),
        runner=SubprocessRunner(children),
        children=children,
        shutdown=ShutdownController(lambda _: None),
        disc_databases=UnreachableDiscDatabases(),
        config_file=state / "config.toml",
        quiet=True,
    )
    with context:
        engine = check_engine(context, _suite(settings))
        files = engine.scan(paths, PathPatterns(()))

        def empty_cache() -> None:
            _ = context.cache.clear(())

        yield Case(lambda: engine.check(files), empty_cache)


@contextmanager
def _decode_case(_state: Path, paths: Sequence[Path], workers: int) -> Generator[Case]:
    ffmpeg = ToolSet[Tool].resolve([Tool.FFMPEG]).path(Tool.FFMPEG)
    runner = SubprocessRunner(ChildRegistry())

    def decode(path: Path) -> int:
        return runner.stream([*decode_argv(ffmpeg, path), *PCM_OUTPUT], _discard).value

    def run() -> int:
        with ThreadPoolExecutor(workers) as pool:
            queued = QUEUED_TASKS_PER_WORKER * workers
            return sum(pool.map(decode, paths, buffersize=queued))

    yield Case(run)


CASES: dict[str, CaseFactory] = {"engine": _engine_case, "ffmpeg decode": _decode_case}


@pytest.mark.parametrize("parallel", [False, True], ids=["workers=1", "workers=W"])
@pytest.mark.parametrize("pipeline", list(CASES))
def test_check_throughput(
    benchmark: BenchmarkFixture,
    tracks: Tracks,
    tmp_path: Path,
    pipeline: str,
    *,
    parallel: bool,
) -> None:
    workers = tracks.workers if parallel else 1
    durations: list[float] = []
    with CASES[pipeline](tmp_path, tracks.paths, workers) as case:

        def timed() -> None:
            started = time.perf_counter()
            _ = case.run()
            durations.append(time.perf_counter() - started)

        benchmark.pedantic(
            timed, setup=case.reset, rounds=ROUNDS, warmup_rounds=WARMUP_ROUNDS
        )
    fastest = min(durations[-ROUNDS:])
    benchmark.extra_info.update(
        workers=workers,
        files=len(tracks.paths),
        min_seconds_per_file=fastest / len(tracks.paths),
    )


def _discard(output: BinaryIO) -> int:
    total = 0
    while chunk := output.read(CHUNK_BYTES):
        total += len(chunk)
    return total
