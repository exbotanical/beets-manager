import time
from dataclasses import dataclass
from fnmatch import fnmatchcase
from io import BytesIO
from typing import TYPE_CHECKING

from beets_manager.checks.analyzers import AnalyzerContext
from beets_manager.config.loader import load_settings
from beets_manager.runtime.processes import StreamedCommand, Tool, ToolSet

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from typing import BinaryIO

    from beets_manager.checks.measurements import Measurement
    from beets_manager.config.model import CheckSettings

TOOL_PATHS: Mapping[Tool, str] = {tool: f"/fake/bin/{tool}" for tool in Tool}


@dataclass(frozen=True, slots=True)
class Recording:
    returncode: int = 0
    stdout: bytes = b""
    stderr: bytes = b""
    seconds: float = 0


@dataclass(frozen=True, slots=True)
class RecordedRunner:
    """Answers each command with the first recording whose pattern it matches.

    A pattern is a sequence of globs that must match argv elements in order, not
    necessarily adjacent ones.
    """

    recordings: Sequence[tuple[tuple[str, ...], Recording]]

    def stream[T](
        self, argv: Sequence[str], consume: Callable[[BinaryIO], T]
    ) -> StreamedCommand[T]:
        command = tuple(argv)
        for pattern, recording in self.recordings:
            if _matches(pattern, command):
                time.sleep(recording.seconds)
                value = consume(BytesIO(recording.stdout))
                return StreamedCommand(
                    command, recording.returncode, recording.stderr, value
                )
        raise LookupError(command)


def _matches(pattern: Sequence[str], argv: Sequence[str]) -> bool:
    remaining = iter(argv)
    return all(any(fnmatchcase(arg, glob) for arg in remaining) for glob in pattern)


def version_recordings(
    ffmpeg: str = "ffmpeg version 8.0", clamav_date: str = "no date"
) -> list[tuple[tuple[str, ...], Recording]]:
    return [
        (("*/file", "--version"), Recording(stdout=b"file-5.46\nmagic\n")),
        (("*/ffprobe", "-version"), Recording(stdout=b"ffprobe version 8.0\n")),
        (("*/ffmpeg", "-version"), Recording(stdout=f"{ffmpeg}\nbuilt\n".encode())),
        (("*/flac", "--version"), Recording(stdout=b"flac 1.5.0\n")),
        (
            ("*/clamscan", "--version"),
            Recording(stdout=f"ClamAV 1.5.4/28194/{clamav_date}\n".encode()),
        ),
    ]


def check_settings() -> CheckSettings:
    return load_settings(None).check


def analyzer_context(
    runner: RecordedRunner,
    notices: list[str] | None = None,
    clock: Callable[[], float] | None = None,
    tools: Mapping[Tool, str] = TOOL_PATHS,
) -> AnalyzerContext:
    sink = notices if notices is not None else []
    if clock is None:
        return AnalyzerContext(runner, ToolSet(tools), check_settings(), sink.append)
    return AnalyzerContext(runner, ToolSet(tools), check_settings(), sink.append, clock)


@dataclass(frozen=True, slots=True)
class StaticFacts:
    """Serves fixed measurements, as a measured file would."""

    measurements: Sequence[Measurement]

    def get[M: Measurement](self, model: type[M]) -> M:
        for measurement in self.measurements:
            if isinstance(measurement, model):
                return measurement
        raise LookupError(model)
