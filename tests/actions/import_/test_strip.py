from typing import TYPE_CHECKING

import pytest
from music_manager_runtime.testing import Recording, fake_tools

from beets_manager.actions.import_.strip import (
    Kept,
    StripFailure,
    Stripped,
    flac_stripper,
    strippable,
)
from beets_manager.common.tools import Tool
from tests.audio import UNSET_MD5, apev2, id3v1, id3v2, write_flac
from tests.fakes import PipedRunner, version_recordings

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.actions.import_.strip import StripOutcome

MD5 = bytes(range(1, 17))
HASH = "ab" * 32
OTHER_HASH = "cd" * 32
TAGS_INTO_STREAMINFO = b"fLaC\x80" + bytes(5) + b"TAG" + bytes(125)


def _hash(digest: str | None) -> Recording:
    if digest is None:
        return Recording(returncode=1)
    return Recording(stdout=f"SHA256={digest}\n".encode())


@pytest.mark.parametrize(
    ("layout", "verdicts", "expected"),
    [
        ((MD5, b"", b""), (0, HASH, HASH), None),
        ((MD5, b"", id3v1()), (0, HASH, HASH), Stripped(("ID3v1",))),
        (
            (MD5, id3v2(), apev2() + id3v1()),
            (0, HASH, HASH),
            Stripped(("ID3v2", "APEv2", "ID3v1")),
        ),
        (
            (MD5, b"", id3v1()),
            (1, HASH, HASH),
            Kept(("ID3v1",), StripFailure.FLAC_TEST),
        ),
        ((UNSET_MD5, id3v2(), b""), (0, HASH, HASH), Stripped(("ID3v2",))),
        (
            (UNSET_MD5, b"", id3v1()),
            (0, HASH, OTHER_HASH),
            Kept(("ID3v1",), StripFailure.AUDIO),
        ),
        (
            (UNSET_MD5, b"", id3v1()),
            (0, None, None),
            Kept(("ID3v1",), StripFailure.AUDIO),
        ),
    ],
    ids=[
        "no-tags",
        "id3v1",
        "id3v2-apev2-and-id3v1",
        "copy-fails-flac-test",
        "unset-md5-same-audio",
        "unset-md5-other-audio",
        "unset-md5-undecodable",
    ],
)
def test_the_file_loses_the_tags_outside_its_stream_only_when_its_audio_stays(
    tmp_path: Path,
    layout: tuple[bytes, bytes, bytes],
    verdicts: tuple[int, str | None, str | None],
    expected: StripOutcome | None,
) -> None:
    md5, prefix, suffix = layout
    test, original_hash, copy_hash = verdicts
    album = tmp_path / "album"
    path = album / "01.flac"
    write_flac(path, {"TITLE": "One"}, md5=md5)
    stream = path.read_bytes()
    _ = path.write_bytes(prefix + stream + suffix)
    before = path.read_bytes()
    runner = PipedRunner(
        [
            (("*/flac", "-t", "-s", "--", "*.strip"), Recording(returncode=test)),
            (("*/ffmpeg", str(path), "hash"), _hash(original_hash)),
            (("*/ffmpeg", "*.strip", "hash"), _hash(copy_hash)),
            *version_recordings(),
        ]
    )
    search_path = fake_tools(tmp_path / "bin", [Tool.FFMPEG, Tool.FLAC])
    started: list[Path] = []
    outcome = flac_stripper(runner, search_path).strip(path, started.append)
    stripped = isinstance(outcome, Stripped)
    assert (
        outcome,
        path.read_bytes() == (stream if stripped else before),
        sorted(album.iterdir()),
        [temporary.parent for temporary in started],
    ) == (expected, True, [path], [album] * (outcome is not None))


def test_a_tag_that_overlaps_the_streaminfo_block_keeps_the_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "01.flac"
    _ = path.write_bytes(TAGS_INTO_STREAMINFO)
    outcome = flac_stripper(PipedRunner([])).strip(path, lambda _: None)
    assert (outcome, path.read_bytes(), sorted(tmp_path.iterdir())) == (
        Kept(("ID3v1",), StripFailure.STREAMINFO),
        TAGS_INTO_STREAMINFO,
        [path],
    )


@pytest.mark.parametrize(
    ("name", "prefix", "suffix", "expected"),
    [
        ("01.flac", b"", id3v1(), ("ID3v1",)),
        ("01.flac", id3v2(), apev2() + id3v1(), ("ID3v2", "APEv2", "ID3v1")),
        ("01.flac", b"", b"", ()),
        ("01.mp3", b"", id3v1(), ()),
    ],
    ids=["id3v1", "id3v2-apev2-and-id3v1", "plain", "not-flac"],
)
def test_the_strippable_tags_are_those_outside_a_flac_stream(
    tmp_path: Path, name: str, prefix: bytes, suffix: bytes, expected: tuple[str, ...]
) -> None:
    path = tmp_path / name
    write_flac(path, {"TITLE": "One"}, md5=MD5)
    _ = path.write_bytes(prefix + path.read_bytes() + suffix)
    assert strippable(path) == expected
