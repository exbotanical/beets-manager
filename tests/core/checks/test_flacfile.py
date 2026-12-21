from typing import TYPE_CHECKING

import pytest

from beets_manager.core.checks.flacfile import (
    StreamBounds,
    Trailer,
    stream_bounds,
    streaminfo_md5,
)
from tests.audio import apev2, id3v1, id3v2, lyrics3v2, write_flac

if TYPE_CHECKING:
    from pathlib import Path

MD5 = bytes(range(1, 17))
APE = apev2()
APE_WITHOUT_HEADER = apev2(header=False)
LYRICS = lyrics3v2()
ID3V1 = id3v1()
ID3V2 = id3v2()
ID3V2_WITH_FOOTER = id3v2(footer=True)


def _flac(tmp_path: Path) -> bytes:
    path = tmp_path / "stream.flac"
    write_flac(path, {"TITLE": "One"}, md5=MD5)
    return path.read_bytes()


@pytest.mark.parametrize(
    ("prefix", "suffix", "trailers"),
    [
        (b"", b"", ()),
        (b"", ID3V1, (Trailer.ID3V1,)),
        (b"", APE, (Trailer.APEV2,)),
        (b"", APE_WITHOUT_HEADER, (Trailer.APEV2,)),
        (b"", LYRICS + ID3V1, (Trailer.LYRICS3V2, Trailer.ID3V1)),
        (b"", APE + ID3V1, (Trailer.APEV2, Trailer.ID3V1)),
        (
            b"",
            APE + LYRICS + ID3V1,
            (Trailer.APEV2, Trailer.LYRICS3V2, Trailer.ID3V1),
        ),
        (ID3V2, b"", ()),
        (ID3V2_WITH_FOOTER + ID3V2, ID3V1, (Trailer.ID3V1,)),
    ],
    ids=[
        "none",
        "id3v1",
        "apev2",
        "apev2-without-header",
        "lyrics3v2-and-id3v1",
        "apev2-and-id3v1",
        "all-three",
        "id3v2",
        "two-id3v2-and-id3v1",
    ],
)
def test_bounds_cover_the_stream_between_the_tags(
    tmp_path: Path, prefix: bytes, suffix: bytes, trailers: tuple[Trailer, ...]
) -> None:
    flac = _flac(tmp_path)
    path = tmp_path / "01.flac"
    _ = path.write_bytes(prefix + flac + suffix)
    bounds = stream_bounds(path)
    stream = path.read_bytes()[bounds.start : bounds.end]
    assert (stream, bounds.trailers, streaminfo_md5(path, len(prefix))) == (
        flac,
        trailers,
        MD5,
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"", StreamBounds(0, None, 0, ())),
        (b"TAG", StreamBounds(3, None, 3, ())),
        (b"fLaC", StreamBounds(4, 0, 4, ())),
        (ID3V1, StreamBounds(128, None, 0, (Trailer.ID3V1,))),
        (b"fLaC" + LYRICS, StreamBounds(4 + len(LYRICS), 0, 4 + len(LYRICS), ())),
        (b"ID3\x04\x00\x00\x80\x00\x00\x00fLaC", StreamBounds(14, None, 14, ())),
        (b"fLaC" + APE[32:-8], StreamBounds(len(APE) - 36, 0, len(APE) - 36, ())),
        (
            b"fLaC" + bytes(40) + APE[34:],
            StreamBounds(len(APE) + 10, 0, len(APE) + 10, ()),
        ),
        (APE_WITHOUT_HEADER[2:], StreamBounds(len(APE) - 34, None, len(APE) - 34, ())),
        (b"fLaC" + APE[:32], StreamBounds(36, 0, 36, ())),
        (
            b"fLaC" + bytes(10) + b"000005LYRICS200" + ID3V1,
            StreamBounds(157, 0, 29, (Trailer.ID3V1,)),
        ),
        (b"fLaC" + APE[-32:-20] + bytes(20), StreamBounds(36, 0, 36, ())),
    ],
    ids=[
        "empty",
        "shorter-than-an-id3v1-tag",
        "only-the-marker",
        "only-an-id3v1-tag",
        "lyrics3v2-without-id3v1",
        "id3v2-size-not-7-bit",
        "apev2-footer-cut-short",
        "apev2-without-its-header",
        "apev2-larger-than-the-file",
        "apev2-header-last",
        "lyrics3v2-footer-without-its-start",
        "apev2-size-below-its-footer",
    ],
)
def test_short_and_malformed_files(
    tmp_path: Path, content: bytes, expected: StreamBounds
) -> None:
    path = tmp_path / "01.flac"
    _ = path.write_bytes(content)
    assert stream_bounds(path) == expected


def test_audio_bytes_that_read_as_a_tag_are_cut_from_the_stream(
    tmp_path: Path,
) -> None:
    flac = bytearray(_flac(tmp_path) + bytes(200))
    flac[-128:-125] = b"TAG"
    path = tmp_path / "01.flac"
    _ = path.write_bytes(flac)
    assert stream_bounds(path) == StreamBounds(
        len(flac), 0, len(flac) - 128, (Trailer.ID3V1,)
    )


@pytest.mark.parametrize(
    ("content", "start", "expected"),
    [
        (b"", 0, None),
        (b"fLaC" + bytes(37), 0, None),
        (b"fLaC\x01" + bytes(37), 0, None),
        (b"xxfLaC\x00" + bytes(21) + MD5, 2, MD5),
        (b"fLaC\x80" + bytes(37), 0, bytes(16)),
    ],
    ids=["empty", "short", "no-streaminfo-first", "at-an-offset", "unset"],
)
def test_streaminfo_md5(
    tmp_path: Path, content: bytes, start: int, expected: bytes | None
) -> None:
    path = tmp_path / "01.flac"
    _ = path.write_bytes(content)
    assert streaminfo_md5(path, start) == expected
