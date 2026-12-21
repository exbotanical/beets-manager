from typing import TYPE_CHECKING

import pytest

from beets_manager.actions.import_.leftovers import plan_leftovers
from beets_manager.actions.import_.phase import FolderRules
from tests.fakes import content_mime_type

if TYPE_CHECKING:
    from pathlib import Path

RULES = FolderRules(
    content_mime_type, {"image/jpeg": "jpg", "image/png": "png"}, frozenset({"flac"})
)


type Case = tuple[dict[str, bytes], list[str], tuple[str, list[str], list[str]]]
CASES: list[Case] = [
    (
        {
            "01.flac": b"x",
            "cover.jpg": b"jpeg",
            "Scans/b.png": b"png ",
            "a.log": b"",
        },
        ["01.flac"],
        ("", ["cover.jpg", "Scans/b.png"], ["a.log"]),
    ),
    # An audio file the import did not copy keeps the folder whole.
    (
        {"01.flac": b"x", "extra.FLAC": b"x", "cover.jpg": b"jpeg"},
        ["01.flac"],
        ("extra.FLAC", [], []),
    ),
    # A JPEG under another name is still an image; a .jpg of text is not.
    (
        {"inlay.png": b"jpeg", "fake.jpg": b"text"},
        [],
        ("", ["inlay.png"], ["fake.jpg"]),
    ),
]


@pytest.mark.parametrize(
    ("files", "consumed", "expected"),
    CASES,
)
def test_plan_leftovers(
    tmp_path: Path,
    files: dict[str, bytes],
    consumed: list[str],
    expected: tuple[str, list[str], list[str]],
) -> None:
    for name, content in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        _ = path.write_bytes(content)
    leftovers = plan_leftovers(
        (tmp_path / name for name in files), {tmp_path / n for n in consumed}, RULES
    )
    kept = leftovers.kept_for
    assert (
        "" if kept is None else str(kept.relative_to(tmp_path)),
        [str(p.relative_to(tmp_path)) for p in leftovers.images],
        [str(p.relative_to(tmp_path)) for p in leftovers.deleted],
    ) == expected
