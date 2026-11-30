from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import Recording

from beets_manager.cli.codes import ExitCode
from beets_manager.cli.commands.audit import audit
from tests.beets_env import AlbumSpec
from tests.cli.harness import Harness

if TYPE_CHECKING:
    from pathlib import Path

    from tests.beets_env import BeetsEnv

PROBE = b'{"streams": [{"codec_name": "flac", "sample_rate": "44100"}]}'


def _library(env: BeetsEnv) -> list[tuple[tuple[str, ...], Recording]]:
    recordings: list[tuple[tuple[str, ...], Recording]] = []
    for artist, decodes in (("Good", True), ("Damaged", False)):
        folder = env.music / artist / "Album"
        _ = env.add_album(AlbumSpec(artist, "Album", folder))
        path = folder / "01 One.flac"
        folder.mkdir(parents=True)
        _ = path.write_text(f"{artist}\n")
        recordings += [
            (("*/ffprobe", str(path)), Recording(stdout=PROBE)),
            (("*/ffmpeg", str(path)), Recording(returncode=0 if decodes else 1)),
            (("*/flac", "-t", str(path)), Recording(returncode=0 if decodes else 1)),
        ]
    return recordings


@pytest.mark.parametrize(
    ("query", "code", "findings"),
    [
        ("albumartist:Good", ExitCode.OK, []),
        (
            None,
            ExitCode.FAILURE,
            [
                "Damaged/Album/01 One.flac: decode: ffmpeg cannot decode the file",
                "Damaged/Album/01 One.flac: flac: flac -t reports an error",
            ],
        ),
    ],
)
def test_audit_decodes_and_tests_library_files(
    beets_env: BeetsEnv,
    tmp_path: Path,
    query: str | None,
    code: ExitCode,
    findings: list[str],
) -> None:
    recordings = _library(beets_env)
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    result = harness.run(lambda ctx: audit(query, ctx=ctx), recordings)
    music = f"{beets_env.music}/"
    lines = [line.removeprefix(music) for line in harness.output_lines()]
    assert (result, lines) == (code, findings)


def test_a_missing_library_file_fails_the_audit(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    recordings = _library(beets_env)
    (beets_env.music / "Good/Album/01 One.flac").unlink()
    harness = Harness(tmp_path, f'beets.config_dir = "{beets_env.root}"')
    result = harness.run(lambda ctx: audit("albumartist:Good", ctx=ctx), recordings)
    assert (result, len(harness.output_lines())) == (ExitCode.FAILURE, 1)
