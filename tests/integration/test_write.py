import shutil
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.processes import (
    ChildRegistry,
    SubprocessRunner,
    ToolSet,
    capture,
)

from beets_manager.common.tools import Tool
from beets_manager.core.checks.flacfile import UNSET_MD5, streaminfo_md5
from beets_manager.interfaces.cli.commands.write import write
from beets_manager.workflows.codes import ExitCode
from tests.audio import vorbis_comments
from tests.beets_env import AlbumSpec
from tests.interfaces.cli.harness import Harness
from tests.sources import DISCOGS_SOURCES

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

pytestmark = pytest.mark.integration

NOISE = "anoisesrc=color=pink:duration=4:sample_rate=44100:seed=5"


def _ffmpeg(*arguments: str) -> bytes:
    ffmpeg = ToolSet[Tool].resolve([Tool.FFMPEG]).path(Tool.FFMPEG)
    argv = [ffmpeg, "-nostdin", "-v", "error", "-y", *arguments]
    result = capture(SubprocessRunner(ChildRegistry()), argv)
    if result.returncode != 0:
        raise RuntimeError(result.stderr)
    return result.stdout


def _decoded_md5(path: Path) -> bytes:
    return _ffmpeg("-i", str(path), "-map", "0:a", "-f", "md5", "-")


def test_write_changes_the_tags_of_a_flac_file_and_not_its_audio(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    if shutil.which("ffmpeg") is None:
        pytest.skip("not installed: ffmpeg")
    folder = beets_env.music / "Steve Reich/Drumming"
    spec = AlbumSpec(
        "Steve Reich",
        "Drumming",
        folder,
        mb_albumid="123",
        flexible={"data_source": "Discogs"},
    )
    _ = beets_env.add_album(spec)
    path = folder / "01 One.flac"
    path.parent.mkdir(parents=True)
    _ = _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        NOISE,
        "-ac",
        "2",
        "-metadata",
        "MUSICBRAINZ_ALBUMID=123",
        str(path),
    )
    stream, decoded = streaminfo_md5(path), _decoded_md5(path)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    harness.sources = DISCOGS_SOURCES
    code = harness.run(lambda ctx: write(ctx=ctx))
    tags = vorbis_comments(path)
    assert (
        code,
        stream != UNSET_MD5,
        streaminfo_md5(path) == stream,
        _decoded_md5(path) == decoded,
        "musicbrainz_albumid" in tags,
        tags.get("discogs_release_id"),
    ) == (ExitCode.OK, True, True, True, False, ["123"])
