from pathlib import Path

import pytest
from music_manager_runtime.fs import FileStamp
from music_manager_runtime.scan import ScannedFile

from beets_manager.core.releases.release import Shape, shape

ROOT = Path("/r")
STAMP = FileStamp(size=1, mtime_ns=0, inode=0, device=0)


def _shape(*names: str) -> Shape:
    files = [ScannedFile(ROOT / name, STAMP) for name in names]
    return shape(ROOT, files, frozenset({"flac"}))


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("CD1", "CD2"),
        ("Disc 1", "Disc 2"),
        ("disk_1", "disk_2"),
        ("Album CD 1", "Album CD 2"),
        ("Side A", "Side B"),
        ("side-a", "side-b"),
        ("Vinyl 1", "Vinyl 2"),
        ("LP1", "LP2"),
    ],
)
def test_folders_named_as_discs_or_sides_make_one_release(
    first: str, second: str
) -> None:
    assert _shape(f"{first}/01.flac", f"{second}/01.flac") is Shape.RELEASE


@pytest.mark.parametrize("folder", ["Bonus", "Discography", "Side Projects", "Live"])
def test_other_folders_of_audio_make_a_folder_of_releases(folder: str) -> None:
    assert _shape("CD1/01.flac", f"{folder}/01.flac") is Shape.CONTAINER


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (("01.flac", "Bonus/01.flac"), Shape.RELEASE),
        (("01.flac", "Bonus/Live/01.flac"), Shape.TOO_DEEP),
        (("CD1/Live/01.flac",), Shape.TOO_DEEP),
        (("cover.jpg",), Shape.EMPTY),
    ],
    ids=["audio-and-a-folder", "audio-too-deep", "disc-too-deep", "no-audio"],
)
def test_audio_directly_in_a_folder_makes_it_a_release(
    names: tuple[str, ...], expected: Shape
) -> None:
    assert _shape(*names) is expected
