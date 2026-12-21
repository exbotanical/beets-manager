from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.core.checks.analyzers import decode_argv

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from typing import BinaryIO

    from music_manager_runtime.processes import CommandRunner

# The first audio stream as 16-bit little-endian PCM in its own channels, on stdout.
PCM_S16_OUTPUT = ("-map", "0:a:0", "-c:a", "pcm_s16le", "-f", "s16le", "-")


@dataclass(frozen=True, slots=True)
class PcmDecoder:
    """Decodes an audio file with ffmpeg and streams its PCM to a consumer."""

    runner: CommandRunner
    ffmpeg: str

    def __call__(self, path: Path, consume: Callable[[BinaryIO], None]) -> bool:
        argv = [*decode_argv(self.ffmpeg, path), *PCM_S16_OUTPUT]
        return self.runner.stream(argv, consume).returncode == 0
