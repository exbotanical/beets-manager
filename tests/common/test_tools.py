from typing import TYPE_CHECKING

import pytest
from beets import __version__ as beets_version
from music_manager_runtime.dependencies import inspect_programs
from music_manager_runtime.testing import RecordedRunner, Recording, fake_tools

from beets_manager.common.tools import Tool, program_table, programs

if TYPE_CHECKING:
    from pathlib import Path

BEETS_RANGE = program_table()[Tool.BEET].supported


@pytest.mark.parametrize(
    ("tool", "output", "expected"),
    [
        (
            Tool.FFMPEG,
            "ffmpeg version 6.1.1-3ubuntu5+esm15 Copyright (c) 2000-2023 the FFmpeg",
            ("6.1.1", None),
        ),
        (Tool.FFMPEG, "ffmpeg version n7.1 Copyright (c) 2000-2024", ("7.1", None)),
        (
            Tool.FFMPEG,
            "ffmpeg version N-117000-g1a2b3c Copyright (c) 2000-2024",
            (None, "ffmpeg -version printed no version"),
        ),
        (Tool.FFPROBE, "ffprobe version 6.1.1-3ubuntu5+esm15", ("6.1.1", None)),
        (Tool.FILE, "file-5.45\nmagic file from /etc/magic", ("5.45", None)),
        (Tool.FLAC, "flac 1.4.3", ("1.4.3", None)),
        (
            Tool.ADB,
            "Android Debug Bridge version 1.0.41\nVersion 37.0.1",
            ("1.0.41", None),
        ),
        (Tool.CLAMSCAN, "ClamAV 1.4.2/27463/Tue Nov 24 22:26:59 2026", ("1.4.2", None)),
        (Tool.CLAMDSCAN, "ClamAV 1.4.2", ("1.4.2", None)),
        (Tool.BEET, f"beets version {beets_version}\nPython", (beets_version, None)),
        (
            Tool.BEET,
            "beets version 99.0",
            (None, f"version 99.0 is outside {BEETS_RANGE}"),
        ),
    ],
)
def test_each_program_reads_its_version_line(
    tmp_path: Path, tool: Tool, output: str, expected: tuple[str | None, str | None]
) -> None:
    runner = RecordedRunner([((f"*/{tool}",), Recording(stdout=output.encode()))])
    search_path = fake_tools(tmp_path / "bin", [tool])
    (status,) = inspect_programs(programs([tool]), runner, search_path).statuses
    version = None if status.problem is not None else str(status.version)
    assert (version, status.problem) == expected


def test_only_required_programs_fail_when_absent(tmp_path: Path) -> None:
    search_path = fake_tools(tmp_path / "bin", [])
    report = inspect_programs(
        programs([Tool.FLAC], [Tool.CLAMDSCAN]), RecordedRunner(()), search_path
    )
    severities = {status.program.tool: status.severity for status in report.statuses}
    assert severities == {Tool.CLAMDSCAN: "warning", Tool.FLAC: "failure"}
