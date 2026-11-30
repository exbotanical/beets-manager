#!/usr/bin/env python3
"""Compares the check engine's parallel speedup with that of a bare ffmpeg decode.

Usage: uv run python scripts/bench.py FILE...

The file count must be a multiple of the worker count, so that no pass ends with idle
workers. The gate passes when the engine's speedup from one worker to the configured
worker count is at least GATE_RATIO times the speedup of the same ffmpeg PCM decode
that the audio analyzer runs, through a pool of the same size.
"""

import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from rich.console import Console

from beets_manager.checks.analyzers import PCM_OUTPUT, decode_argv
from beets_manager.checks.spectrum import CHUNK_BYTES
from beets_manager.checks.suite import CheckSuite
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import check_engine
from beets_manager.config.loader import load_settings
from beets_manager.runtime.dirs import AppDirs
from beets_manager.runtime.errors import ExitCode
from beets_manager.runtime.fs import PathPatterns
from beets_manager.runtime.priority import worker_count
from beets_manager.runtime.processes import (
    ChildRegistry,
    SubprocessRunner,
    Tool,
    ToolSet,
)
from beets_manager.runtime.signals import ShutdownController

# The checks whose tools every development machine has; flac and ClamAV are optional.
BENCHED_CHECKS = frozenset({"content", "decode", "transcode"})
GATE_RATIO = 0.85
QUEUED_TASKS_PER_WORKER = 2


def time_engine(paths: list[Path], workers: int) -> float:
    settings = load_settings(None)
    resources = settings.resources.model_copy(update={"workers": workers})
    settings = settings.model_copy(update={"resources": resources})
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        children = ChildRegistry()
        context = AppContext(
            settings=settings,
            dirs=AppDirs(root, root, root, root, root),
            runner=SubprocessRunner(children),
            children=children,
            shutdown=ShutdownController(lambda _: None),
            quiet=True,
        )
        with context:
            suite = CheckSuite.from_settings(settings.check).select(BENCHED_CHECKS)
            engine = check_engine(context, suite)
            report = engine.check(engine.scan(paths, PathPatterns(())))
    return report.perf.wall_ms / 1000


def time_decode(paths: list[Path], workers: int) -> float:
    ffmpeg = ToolSet.resolve([Tool.FFMPEG]).path(Tool.FFMPEG)
    runner = SubprocessRunner(ChildRegistry())

    def decode(path: Path) -> int:
        return runner.stream([*decode_argv(ffmpeg, path), *PCM_OUTPUT], _discard).value

    started = time.perf_counter()
    with ThreadPoolExecutor(workers) as pool:
        _ = sum(pool.map(decode, paths, buffersize=QUEUED_TASKS_PER_WORKER * workers))
    return time.perf_counter() - started


def main(arguments: list[str]) -> ExitCode:
    console = Console(soft_wrap=True)
    paths = [Path(argument) for argument in arguments]
    workers = worker_count(load_settings(None).resources)
    if not paths or len(paths) % workers:
        console.out(f"bench.py: give a multiple of {workers} files, not {len(paths)}")
        return ExitCode.USAGE
    speedups: dict[str, float] = {}
    for name, timer in (("ffmpeg decode", time_decode), ("engine", time_engine)):
        single, parallel = timer(paths, 1), timer(paths, workers)
        speedups[name] = single / parallel
        timings = [
            f"{name}: {len(paths)} files",
            f"workers=1 {single:.2f} s",
            f"workers={workers} {parallel:.2f} s",
            f"speedup {speedups[name]:.2f}",
        ]
        console.out("; ".join(timings))
    target = GATE_RATIO * speedups["ffmpeg decode"]
    passed = speedups["engine"] >= target
    verdict = "passes" if passed else "fails"
    decode_speedup = speedups["ffmpeg decode"]
    engine = f"engine {speedups['engine']:.2f} against {target:.2f}"
    comparison = f"{GATE_RATIO} x ffmpeg decode {decode_speedup:.2f}"
    console.out(f"gate {verdict}: {engine}, {comparison}")
    return ExitCode.OK if passed else ExitCode.FAILURE


def _discard(output: BinaryIO) -> int:
    total = 0
    while chunk := output.read(CHUNK_BYTES):
        total += len(chunk)
    return total


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
