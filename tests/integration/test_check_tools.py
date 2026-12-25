import shutil
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import (
    ChildRegistry,
    FileSlice,
    SubprocessRunner,
    ToolSet,
    capture,
)
from music_manager_runtime.scan import PathPatterns
from music_manager_runtime.signals import ShutdownController

from beets_manager.actions.import_.strip import (
    Kept,
    StripFailure,
    Stripped,
    flac_stripper,
)
from beets_manager.common.dirs import BeetsManagerDirs
from beets_manager.common.tools import Tool
from beets_manager.core.checks.flacfile import UNSET_MD5, streaminfo_md5
from beets_manager.core.checks.suite import CheckSuite
from beets_manager.workflows.console.render import finding_line
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.engines import check_engine
from tests.audio import apev2, id3v1, id3v2
from tests.core.discs.fakes import UnreachableDiscDatabases

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.core.config.model import Settings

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
        disc_databases=UnreachableDiscDatabases(),
        config_file=tmp_path / "config.toml",
        quiet=True,
    )
    with context:
        suite = CheckSuite.from_settings(settings.check).select(checks)
        engine = check_engine(context, suite)
        report = engine.check(engine.scan([root], PathPatterns(())))
    return [finding_line(f).replace(f"{root}/", "") for f in report.findings]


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


def _tested_flac(tmp_path: Path) -> bytes:
    source = tmp_path / "source.flac"
    _ffmpeg("-f", "lavfi", "-i", NOISE, str(source))
    return source.read_bytes()


def _damaged(data: bytes) -> bytes:
    damaged = bytearray(data)
    damaged[len(data) // 2 : len(data) // 2 + 4096] = bytes(4096)
    return bytes(damaged)


@pytest.mark.parametrize(
    ("tagged", "expected"),
    [
        (
            (False, id3v1()),
            ["01.flac: flac: flac -t skips the tags after the FLAC stream: ID3v1"],
        ),
        (
            (True, id3v1()),
            [
                "01.flac: flac: flac -t reports an error",
                "01.flac: flac: flac -t skips the tags after the FLAC stream: ID3v1",
            ],
        ),
        (
            (False, apev2()),
            ["01.flac: flac: flac -t skips the tags after the FLAC stream: APEv2"],
        ),
    ],
    ids=["undamaged-id3v1", "damaged-id3v1", "undamaged-apev2"],
)
def test_flac_test_skips_trailing_tags_and_reports_damage(
    settings: Settings,
    tmp_path: Path,
    album: Path,
    tagged: tuple[bool, bytes],
    expected: list[str],
) -> None:
    _require("flac")
    damage, suffix = tagged
    data = _tested_flac(tmp_path)
    _ = (album / "01.flac").write_bytes((_damaged(data) if damage else data) + suffix)
    assert _check(settings, tmp_path, album, frozenset({"flac"})) == expected


def test_a_stream_cut_short_by_a_false_trailer_fails_the_flac_test(
    tmp_path: Path, album: Path
) -> None:
    _require("flac")
    path = album / "01.flac"
    _ = path.write_bytes(_tested_flac(tmp_path))
    flac = ToolSet[Tool].resolve([Tool.FLAC]).path(Tool.FLAC)
    cut = FileSlice(path, path.stat().st_size - len(id3v1()))
    whole = FileSlice(path, path.stat().st_size)
    runner = SubprocessRunner(ChildRegistry())
    statuses = [
        capture(runner, [flac, "-t", "-s", "-"], stdin=stream).returncode
        for stream in (whole, cut)
    ]
    assert [status == 0 for status in statuses] == [True, False]


def test_stripping_keeps_the_streaminfo_and_passes_the_flac_test(
    tmp_path: Path, album: Path
) -> None:
    _require("flac")
    stream = _tested_flac(tmp_path)
    path = album / "01.flac"
    _ = path.write_bytes(id3v2() + stream + apev2() + id3v1())
    runner = SubprocessRunner(ChildRegistry())
    outcome = flac_stripper(runner).strip(path, lambda _: None)
    flac = ToolSet[Tool].resolve([Tool.FLAC]).path(Tool.FLAC)
    tested = capture(runner, [flac, "-t", "-s", "--", str(path)]).returncode
    md5 = streaminfo_md5(path)
    assert (outcome, path.read_bytes() == stream, md5 != UNSET_MD5, tested) == (
        Stripped(("ID3v2", "APEv2", "ID3v1")),
        True,
        True,
        0,
    )


def test_a_copy_that_fails_the_flac_test_keeps_the_original(
    tmp_path: Path, album: Path
) -> None:
    _require("flac")
    data = bytearray(_tested_flac(tmp_path))
    data[-len(id3v1()) : -len(id3v1()) + 3] = b"TAG"
    path = album / "01.flac"
    _ = path.write_bytes(data)
    outcome = flac_stripper(SubprocessRunner(ChildRegistry())).strip(
        path, lambda _: None
    )
    assert (outcome, path.read_bytes() == data, sorted(album.iterdir())) == (
        Kept(("ID3v1",), StripFailure.FLAC_TEST),
        True,
        [path],
    )


def test_clean_file_passes_the_malware_scan(
    settings: Settings, tmp_path: Path, album: Path
) -> None:
    _require("clamscan")
    _ = (album / "notes.txt").write_text("liner notes\n")
    assert _check(settings, tmp_path, album, frozenset({"malware"})) == []
