from pathlib import Path

import pytest

from beets_manager.actions.import_.images import (
    free_path,
    image_renames,
    with_extension,
)
from beets_manager.actions.import_.journal.events import ImageRenamed
from beets_manager.actions.import_.phase import FolderRules
from tests.fakes import content_mime_type

RULES = FolderRules(
    content_mime_type, {"image/jpeg": "jpg", "image/png": "png"}, frozenset({"flac"})
)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/a.b/c", "/a.b/c.jpg"),
        ("/a/back.JPEG", "/a/back.jpg"),
        ("/a/.hidden", "/a/.hidden.jpg"),
        ("/a/two.dots.png", "/a/two.dots.jpg"),
    ],
)
def test_with_extension(path: str, expected: str) -> None:
    assert with_extension(Path(path), "jpg") == Path(expected)


@pytest.mark.parametrize(
    ("taken", "path", "expected"),
    [
        (["cover.jpg", "cover (2).jpg"], "cover.jpg", "cover (3).jpg"),
        (["cover.jpg"], "back.jpg", "back.jpg"),
        ([".hidden"], ".hidden", ".hidden (2)"),
    ],
)
def test_free_path(taken: list[str], path: str, expected: str) -> None:
    names = {Path(name) for name in taken}
    assert free_path(Path(path), names.__contains__) == Path(expected)


def test_image_renames_follow_content_and_see_earlier_renames(tmp_path: Path) -> None:
    files = {
        "Scans/Back.JPEG": b"jpeg back",
        "cover.jpeg": b"jpeg other",
        "cover.jpg": b"jpeg cover",
        "front.png": b"png front",
        "inlay.png": b"jpeg inlay",
        "notes.png": b"text",
    }
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(content)
    renames = image_renames((tmp_path / name for name in files), RULES)
    assert renames == [
        ImageRenamed(source=tmp_path / s, destination=tmp_path / d)
        for s, d in [
            ("Scans/Back.JPEG", "Scans/Back.jpg"),
            ("cover.jpeg", "cover (2).jpg"),
            ("inlay.png", "inlay.jpg"),
        ]
    ]
