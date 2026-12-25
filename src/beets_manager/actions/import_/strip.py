import os
import secrets
import shutil
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from typing import TYPE_CHECKING

from music_manager_runtime.dependencies import ensure_programs
from music_manager_runtime.fs import fsync_directory
from music_manager_runtime.processes import capture

from beets_manager.common.files import file_extension
from beets_manager.common.tools import Tool, programs
from beets_manager.core.checks.analyzers import (
    HASH_OUTPUT,
    decode_argv,
    hashed_pcm_sha256,
)
from beets_manager.core.checks.checks import FLAC_EXTENSION
from beets_manager.core.checks.flacfile import UNSET_MD5, stream_bounds, streaminfo_md5

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.processes import CommandRunner, ToolSet

COPY_CHUNK_BYTES = 1 << 20


class StripFailure(StrEnum):
    """How the stripped copy of a FLAC file differs from the file."""

    # The copy has another STREAMINFO block.
    STREAMINFO = "streaminfo"
    # The copy decodes to other audio.
    AUDIO = "audio"
    # flac -t reports an error in the copy.
    FLAC_TEST = "flac_test"


@dataclass(frozen=True, slots=True)
class Stripped:
    """The file's copy without ``removed``, the tags outside its stream, replaced it."""

    removed: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Kept:
    """The file kept ``removed``, because its copy failed ``reason``."""

    removed: tuple[str, ...]
    reason: StripFailure


type StripOutcome = Stripped | Kept


def strippable(path: Path) -> tuple[str, ...]:
    """Return the tags outside the FLAC stream of ``path`` that an import strips.

    The import removes them from its copy when the copy keeps the audio.
    """
    if file_extension(path) != FLAC_EXTENSION:
        return ()
    bounds = stream_bounds(path)
    return bounds.outside if bounds.start is not None else ()


@dataclass(frozen=True, slots=True)
class FlacStripper:
    """Removes the bytes outside a file's FLAC stream, when that keeps its audio.

    The copy of the stream goes to a new file beside the original, which it
    replaces only when its STREAMINFO block equals the original's, flac -t passes
    it, and, when the STREAMINFO MD5 is unset, ffmpeg decodes both to the same PCM.
    """

    runner: CommandRunner
    tools: Callable[[], ToolSet[Tool]]

    def strip(
        self, path: Path, starting: Callable[[Path], None]
    ) -> StripOutcome | None:
        """Strip ``path``; None when it has nothing outside a FLAC stream.

        ``starting`` receives the path of the copy before the copy exists.
        """
        bounds = stream_bounds(path)
        if bounds.start is None or not bounds.outside:
            return None
        temporary = path.with_name(f".{path.name}.{secrets.token_hex(8)}.strip")
        starting(temporary)
        _copy_range(path, bounds.start, bounds.end, temporary)
        if (reason := self._difference(path, bounds.start, temporary)) is not None:
            temporary.unlink()
            return Kept(bounds.outside, reason)
        _ = temporary.replace(path)
        fsync_directory(path.parent)
        return Stripped(bounds.outside)

    def _difference(
        self, original: Path, start: int, copy: Path
    ) -> StripFailure | None:
        md5 = streaminfo_md5(original, start)
        if md5 is None or streaminfo_md5(copy) != md5:
            return StripFailure.STREAMINFO
        if md5 == UNSET_MD5:
            before = self._decoded(original)
            if before is None or before != self._decoded(copy):
                return StripFailure.AUDIO
        flac = self.tools().path(Tool.FLAC)
        if capture(self.runner, [flac, "-t", "-s", "--", str(copy)]).returncode:
            return StripFailure.FLAC_TEST
        return None

    def _decoded(self, path: Path) -> str | None:
        ffmpeg = self.tools().path(Tool.FFMPEG)
        hashed = capture(self.runner, [*decode_argv(ffmpeg, path), *HASH_OUTPUT])
        return hashed_pcm_sha256(hashed)


def flac_stripper(
    runner: CommandRunner, search_path: str | None = None
) -> FlacStripper:
    """Return a stripper that looks up and checks flac and ffmpeg on first use."""

    @cache
    def tools() -> ToolSet[Tool]:
        return ensure_programs(programs([Tool.FFMPEG, Tool.FLAC]), runner, search_path)

    return FlacStripper(runner, tools)


def _copy_range(source: Path, start: int, end: int, destination: Path) -> None:
    with source.open("rb") as reader, destination.open("xb") as writer:
        _ = reader.seek(start)
        remaining = end - start
        while remaining > 0 and (
            chunk := reader.read(min(COPY_CHUNK_BYTES, remaining))
        ):
            _ = writer.write(chunk)
            remaining -= len(chunk)
        writer.flush()
        os.fsync(writer.fileno())
    shutil.copymode(source, destination)
