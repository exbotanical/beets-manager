import os
from pathlib import Path, PurePosixPath

import pytest

from beets_manager.adapters.device.listing import (
    FileState,
    Listing,
    local_listing,
    parse_files,
    parse_folders,
)

P = PurePosixPath


def _write(root: Path, name: str, data: bytes, modified: float) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(data)
    os.utime(path, (modified, modified))


def test_local_listing_reports_files_and_folders_without_reserved_entries(
    tmp_path: Path,
) -> None:
    _write(tmp_path, "Artist/Album (2001)/01 Song.flac", b"abc", 1_700_000_000.5)
    _write(tmp_path, ".stfolder/syncthing-folder-1.txt", b"x", 1)
    _write(tmp_path, ".stignore", b".thumbnails", 1)
    _write(tmp_path, ".stversions/Artist/old.flac", b"old", 1)

    assert local_listing(tmp_path) == Listing(
        {
            P("Artist/Album (2001)/01 Song.flac"): FileState(3, 1_700_000_000.5),
            P(".stversions/Artist/old.flac"): FileState(3, 1),
        },
        frozenset(
            {
                P("Artist"),
                P("Artist/Album (2001)"),
                P(".stversions"),
                P(".stversions/Artist"),
            }
        ),
    )


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (b"", {}),
        (
            b"12\t1796741036.670000000\tA/01 Tab\tName.flac\0",
            {P("A/01 Tab\tName.flac"): FileState(12, 1796741036.67)},
        ),
        (
            (
                "5\t1.000000000\tÉ/x\u2019y.flac\0"
                "36\t2.0\t.thumbnails/.database_uuid\0"
                "13\t3.0\t.stfolder/DO_NOT_DELETE.txt\0"
            ).encode(),
            {P("É/x\u2019y.flac"): FileState(5, 1.0)},
        ),
    ],
    ids=["empty", "tab in name", "reserved entries dropped"],
)
def test_parse_files(output: bytes, expected: dict[PurePosixPath, FileState]) -> None:
    assert parse_files(output) == expected


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        (b"", frozenset[PurePosixPath]()),
        (b"A\0A/B\0.thumbnails\0.stfolder\0", frozenset({P("A"), P("A/B")})),
    ],
    ids=["empty", "reserved dropped"],
)
def test_parse_folders(output: bytes, expected: frozenset[PurePosixPath]) -> None:
    assert parse_folders(output) == expected
