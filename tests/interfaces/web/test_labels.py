import os
from typing import TYPE_CHECKING

import pytest

from beets_manager.common.text import readable
from beets_manager.core.plan.store import ResultStore
from beets_manager.interfaces.web.labels import NameLabel, name_label, release_key

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize(
    ("raw", "text"),
    [
        (b"caf\xe9", "café"),
        (b"\x81\x8d\x8f\x90\x9d", "\ufffd" * 5),
        (b"caf\xc3\xa9 \xe9", "café é"),
    ],
    ids=["cp1252", "undefined-bytes", "utf-8-kept"],
)
def test_bytes_that_are_not_utf_8_read_as_cp1252(raw: bytes, text: str) -> None:
    assert readable(raw) == text


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (os.fsdecode(b"caf\xe9"), NameLabel("café", not_utf8=True, raw="caf\\xe9")),
        ("café", NameLabel("café", not_utf8=False, raw=None)),
    ],
    ids=["not-utf-8", "utf-8"],
)
def test_a_name_label_shows_the_bytes_of_a_name_that_is_not_utf_8(
    tmp_path: Path, name: str, expected: NameLabel
) -> None:
    assert name_label(tmp_path / name) == expected


def test_an_undecodable_name_keeps_its_key(tmp_path: Path) -> None:
    folder = tmp_path / os.fsdecode(b"caf\xe9")
    assert release_key(folder) == ResultStore(tmp_path).path(folder).stem
