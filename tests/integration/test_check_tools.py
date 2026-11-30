import shutil
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import (
    ChildRegistry,
    SubprocessRunner,
    ToolSet,
    capture,
)
from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.checks.suite import CheckSuite
from beets_manager.cli.context import AppContext
from beets_manager.cli.engines import check_engine
from beets_manager.dirs import BeetsManagerDirs
from beets_manager.tools import Tool

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.config.model import Settings

pytestmark = pytest.mark.integration

AUDIO_CHECKS = frozenset({"type", "content", "decode", "transcode"})
NOISE = "anoisesrc=color=pink:duration=4:sample_rate=44100:seed=5"


def _require(*tools: str) -> None:
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        pytest.skip(f"not installed: {', '.join(missing)}")


def _ffmpeg(*arguments: str) -> None:
    ffmpeg = ToolSet[Tool].resolve([Tool.FFMPEG]).path(Tool.FFMPEG)
    argv = [ffmpeg, "-nostdin", "-v", "error", "-y", *arguments]
    result = capture(SubprocessRunner(ChildRegistry()), argv)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)


def _check(
    settings: Settings, tmp_path: Path, root: Path, checks: frozenset[str]
) -> list[str]:
    state = tmp_path / "state"
    children = ChildRegistry()
    context = AppContext(
        settings=settings,
        dirs=BeetsManagerDirs(state, state, state, state, state),
        runner=SubprocessRunner(children),
        children=children,
        shutdown=ShutdownController(lambda _: None),
        quiet=True,
    )
    with context:
        suite = CheckSuite.from_settings(settings.check).select(checks)
        engine = check_engine(context, suite)
        report = engine.check(engine.scan([root], PathPatterns(())))
    return [finding.render().replace(f"{root}/", "") for finding in report.findings]


@pytest.fixture
def album(tmp_path: Path) -> Path:
    _require("ffmpeg", "ffprobe", "file")
    folder = tmp_path / "album"
    folder.mkdir()
    return folder


def test_genuine_flac_passes(settings: Settings, tmp_path: Path, album: Path) -> None:
    _ffmpeg("-f", "lavfi", "-i", NOISE, "-ac", "2", str(album / "01.flac"))
    assert _check(settings, tmp_path, album, AUDIO_CHECKS) == []


def test_flac_from_a_128k_mp3_is_a_transcode(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    mp3 = tmp_path / "source.mp3"
    _ffmpeg("-f", "lavfi", "-i", NOISE, "-ac", "2", "-b:a", "128k", str(mp3))
    _ffmpeg("-i", str(mp3), str(album / "01.flac"))
    findings = _check(settings, tmp_path, album, AUDIO_CHECKS)
    assert [line.split(": ")[1] for line in findings] == ["transcode"]


def test_mp3_with_an_embedded_cover_passes(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    cover = tmp_path / "cover.jpg"
    _ffmpeg("-f", "lavfi", "-i", "color=c=red:s=64x64", "-frames:v", "1", str(cover))
    _ffmpeg(
        *("-f", "lavfi", "-i", NOISE, "-i", str(cover)),
        *(
            "-map",
            "0:a",
            "-map",
            "1:v",
            "-c:v",
            "copy",
            "-disposition:v",
            "attached_pic",
        ),
        str(album / "01.mp3"),
    )
    assert _check(settings, tmp_path, album, AUDIO_CHECKS) == []


def test_damaged_and_mislabelled_files_fail(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    source = tmp_path / "source.flac"
    _ffmpeg("-f", "lavfi", "-i", NOISE, str(source))
    data = bytearray(source.read_bytes())
    data[len(data) // 3 : len(data) // 3 + 4096] = bytes(4096)
    _ = (album / "01.flac").write_bytes(data)
    _ = (album / "02.mp3").write_text("not audio\n")
    _ = (album / "setup.exe").write_text("binary\n")
    findings = _check(settings, tmp_path, album, AUDIO_CHECKS)
    assert [line.split(": ")[:2] for line in findings] == [
        ["01.flac", "decode"],
        ["02.mp3", "content"],
        ["setup.exe", "type"],
    ]


def test_flac_test_reports_damage(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    _require("flac")
    source = tmp_path / "source.flac"
    _ffmpeg("-f", "lavfi", "-i", NOISE, str(source))
    data = bytearray(source.read_bytes())
    data[len(data) // 2 : len(data) // 2 + 4096] = bytes(4096)
    _ = (album / "01.flac").write_bytes(data)
    assert _check(settings, tmp_path, album, frozenset({"flac"})) == [
        "01.flac: flac: flac -t reports an error"
    ]


def test_clean_file_passes_the_malware_scan(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    _require("clamscan")
    _ = (album / "notes.txt").write_text("liner notes\n")
    assert _check(settings, tmp_path, album, frozenset({"malware"})) == []
