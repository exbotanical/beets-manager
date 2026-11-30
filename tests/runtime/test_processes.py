import signal
import threading
from typing import TYPE_CHECKING, BinaryIO

import pytest

from beets_manager.runtime.errors import MissingToolError
from beets_manager.runtime.processes import (
    ChildRegistry,
    CompletedCommand,
    SubprocessRunner,
    Tool,
    ToolSet,
    capture,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_capture_returns_status_and_both_streams() -> None:
    runner = SubprocessRunner(ChildRegistry())
    result = capture(runner, ["sh", "-c", "printf out; printf err >&2; exit 3"])
    assert (result.returncode, result.stdout, result.stderr) == (3, b"out", b"err")


def test_stream_drains_output_the_consumer_leaves() -> None:
    runner = SubprocessRunner(ChildRegistry())

    def first_byte(output: BinaryIO) -> bytes:
        return output.read(1)

    result = runner.stream(["sh", "-c", "head -c 1000000 /dev/zero"], first_byte)
    assert (result.returncode, result.value) == (0, b"\0")


def test_terminate_all_ends_running_children(tmp_path: Path) -> None:
    children = ChildRegistry()
    runner = SubprocessRunner(children)
    started = tmp_path / "started"
    argv = ["sh", "-c", 'touch "$0"; exec sleep 30', str(started)]
    results: list[CompletedCommand] = []
    worker = threading.Thread(target=lambda: results.append(capture(runner, argv)))
    worker.start()
    while not started.exists():
        _ = threading.Event().wait(0.01)
    children.terminate_all(grace_seconds=5)
    worker.join(timeout=10)
    assert [result.returncode for result in results] == [-signal.SIGTERM]


def _bin(tmp_path: Path, *names: str) -> str:
    for name in names:
        tool = tmp_path / name
        _ = tool.write_text("#!/bin/sh\n")
        tool.chmod(0o755)
    return str(tmp_path)


def test_resolve_finds_required_and_present_optional_tools(tmp_path: Path) -> None:
    search_path = _bin(tmp_path, "ffmpeg", "clamdscan")
    tools = ToolSet.resolve(
        [Tool.FFMPEG], [Tool.CLAMDSCAN, Tool.FLAC], search_path=search_path
    )
    observed = (
        tools.path(Tool.FFMPEG),
        tools.has(Tool.CLAMDSCAN),
        tools.has(Tool.FLAC),
    )
    assert observed == (str(tmp_path / "ffmpeg"), True, False)


def test_resolve_raises_for_a_missing_required_tool(tmp_path: Path) -> None:
    with pytest.raises(MissingToolError):
        _ = ToolSet.resolve(
            [Tool.FFMPEG, Tool.FLAC], search_path=_bin(tmp_path, "ffmpeg")
        )


def test_path_of_an_absent_tool_raises() -> None:
    with pytest.raises(MissingToolError):
        _ = ToolSet({}).path(Tool.FLAC)
