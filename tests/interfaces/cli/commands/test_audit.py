from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.fs import sha256_file
from music_manager_runtime.testing import Recording

from beets_manager.core.checks.overrides import (
    OVERRIDES_FIELD,
    Justified,
    override_key,
    override_line,
)
from beets_manager.interfaces.cli.commands.audit import audit
from beets_manager.workflows.codes import ExitCode
from tests.audio import write_flac
from tests.beets_env import AlbumSpec
from tests.fakes import piped
from tests.interfaces.cli.harness import Harness

if TYPE_CHECKING:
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
            (("*/flac", "-t", piped(path)), Recording(returncode=0 if decodes else 1)),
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


DAMAGED_FILE = "Damaged/Album/01 One.flac"
DECODE_OVERRIDDEN = (
    f"{DAMAGED_FILE}: decode: ffmpeg cannot decode the file (overridden)"
)
FLAC_FAILED = f"{DAMAGED_FILE}: flac: flac -t reports an error"
MD5 = bytes(range(1, 17))


def _record(env: BeetsEnv, checks: tuple[str, ...], key: str) -> None:
    """Record an override of each of ``checks`` on the damaged file, by ``key``."""
    library = env.open()
    (damaged,) = library.albums(library.parse_query("albumartist:Damaged"))
    lines = [
        override_line(
            Justified(
                day=date(2026, 12, 9),
                check=check,
                path=Path("01 One.flac"),
                detail="damaged",
                justification="the source is damaged",
                key=key,
            ),
            Path("01 One.flac"),
            key,
        )
        for check in checks
    ]
    library.set_fields(damaged.id, {OVERRIDES_FIELD: "\n".join(lines)})


def _audit(
    env: BeetsEnv, tmp_path: Path, recordings: list[tuple[tuple[str, ...], Recording]]
) -> tuple[ExitCode, list[str]]:
    harness = Harness(tmp_path, f'beets.config_dir = "{env.root}"')
    result = harness.run(lambda ctx: audit(None, ctx=ctx), recordings)
    music = f"{env.music}/"
    return result, [line.removeprefix(music) for line in harness.output_lines()]


@pytest.mark.parametrize(
    ("recorded", "expected"),
    [
        (("decode",), (ExitCode.FAILURE, [DECODE_OVERRIDDEN, FLAC_FAILED])),
        (
            ("decode", "flac"),
            (ExitCode.OK, [DECODE_OVERRIDDEN, f"{FLAC_FAILED} (overridden)"]),
        ),
    ],
    ids=["one-check", "every-check"],
)
def test_audit_reports_a_recorded_override_as_overridden(
    beets_env: BeetsEnv,
    tmp_path: Path,
    recorded: tuple[str, ...],
    expected: tuple[ExitCode, list[str]],
) -> None:
    recordings = _library(beets_env)
    # The file is no FLAC file and ffmpeg cannot decode it: its key is its content.
    key = override_key(sha256_file(beets_env.music / DAMAGED_FILE), None)
    _record(beets_env, recorded, key)
    assert _audit(beets_env, tmp_path, recordings) == expected


@pytest.mark.parametrize(
    ("tags", "md5", "expected"),
    [
        ({"TITLE": "Retagged"}, MD5, (ExitCode.OK, f"{FLAC_FAILED} (overridden)")),
        ({"TITLE": "One"}, bytes(reversed(MD5)), (ExitCode.FAILURE, FLAC_FAILED)),
    ],
    ids=["tags-rewritten", "audio-changed"],
)
def test_an_override_follows_the_audio_and_not_the_tags(
    beets_env: BeetsEnv,
    tmp_path: Path,
    tags: dict[str, str],
    md5: bytes,
    expected: tuple[ExitCode, str],
) -> None:
    recordings = _library(beets_env)
    path = beets_env.music / DAMAGED_FILE
    write_flac(path, {"TITLE": "One"}, md5=MD5)
    _record(beets_env, ("decode", "flac"), f"flac-md5 {MD5.hex()}")
    write_flac(path, tags, md5=md5)
    code, output = _audit(beets_env, tmp_path, recordings)
    assert (code, output[-1]) == expected
