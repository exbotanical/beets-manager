import hashlib
import os
from pathlib import Path

import pytest

from beets_manager.runtime.errors import UsageError
from beets_manager.runtime.fs import (
    FolderScanner,
    PathPatterns,
    atomic_write,
    sha256_file,
)


def _make(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_text(name)


def _scan(
    roots: list[Path], skip: tuple[str, ...] = (), ignore: tuple[str, ...] = ()
) -> list[Path]:
    scanner = FolderScanner(PathPatterns(ignore))
    return [scanned.path for scanned in scanner.scan(roots, PathPatterns(skip))]


def test_follows_symlinked_dirs(tmp_path: Path) -> None:
    _make(tmp_path, "library/album/01.flac", "library/album/cover.jpg")
    share = tmp_path / "share"
    share.mkdir()
    (share / "album").symlink_to(tmp_path / "library/album")
    assert _scan([share]) == [share / "album/01.flac", share / "album/cover.jpg"]


def test_stops_at_directory_cycles(tmp_path: Path) -> None:
    _make(tmp_path, "album/01.flac")
    (tmp_path / "album/loop").symlink_to(tmp_path / "album")
    assert _scan([tmp_path / "album"]) == [tmp_path / "album/01.flac"]


def test_skip_globs(tmp_path: Path) -> None:
    _make(tmp_path, "album/01.flac", "album/video.mp4", "album/02.flac")
    found = _scan([tmp_path / "album"], skip=("*/01.flac", "*.mp4"))
    assert found == [tmp_path / "album/02.flac"]


def test_ignore_list(tmp_path: Path) -> None:
    _make(tmp_path, "downloads/album/01.flac", "downloads/incomplete/x.flac")
    ignore = (str(tmp_path / "downloads/incomplete"),)
    found = _scan([tmp_path / "downloads"], ignore=ignore)
    assert found == [tmp_path / "downloads/album/01.flac"]


def test_dedupes_paths(tmp_path: Path) -> None:
    _make(tmp_path, "album/01.flac")
    album = tmp_path / "album"
    assert _scan([album, album / "01.flac", album]) == [album / "01.flac"]


def test_paths_stay_unresolved_and_normalized(tmp_path: Path) -> None:
    _make(tmp_path, "album/01.flac")
    os.chdir(tmp_path)
    assert _scan([Path("album/../album")]) == [tmp_path / "album/01.flac"]


def test_missing_path_raises(tmp_path: Path) -> None:
    with pytest.raises(UsageError):
        _ = _scan([tmp_path / "absent"])


@pytest.mark.parametrize(
    ("patterns", "path", "expected"),
    [
        (("/a/b",), "/a/b", True),
        (("/a/b",), "/a/b/c/d.flac", True),
        (("/a/b",), "/a/bc/d.flac", False),
        (("*/01.flac",), "/a/b/01.flac", True),
        (("/a/*.flac",), "/a/b/c.flac", True),
        (("*.FLAC",), "/a/b.flac", False),
        (("/a/[bc]/x",), "/a/c/x", True),
        ((), "/a", False),
    ],
)
def test_path_patterns(*, patterns: tuple[str, ...], path: str, expected: bool) -> None:
    assert PathPatterns(patterns).matches(Path(path)) is expected


def test_atomic_write_replaces_the_file(tmp_path: Path) -> None:
    target = tmp_path / "plan.json"
    _ = target.write_bytes(b"old")
    atomic_write(target, b"new")
    assert (target.read_bytes(), sorted(tmp_path.iterdir())) == (b"new", [target])


def test_sha256_file(tmp_path: Path) -> None:
    path = tmp_path / "data"
    _ = path.write_bytes(b"x" * 10_000)
    assert sha256_file(path) == hashlib.sha256(b"x" * 10_000).digest()
