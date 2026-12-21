import os
from pathlib import Path

import pytest
from music_manager_runtime.config import FrozenModel

from beets_manager.common.stored_paths import StoredPath


class _Stored(FrozenModel):
    path: StoredPath
    paths: tuple[StoredPath, ...] = ()
    maybe: StoredPath | None = None


class _Plain(FrozenModel):
    path: Path


UTF_8 = Path("/d/café")
NOT_UTF_8 = Path(os.fsdecode(b"/d/caf\xe9"))


@pytest.mark.parametrize("path", [UTF_8, NOT_UTF_8], ids=["utf-8", "not-utf-8"])
def test_a_stored_path_reads_back_from_json_and_from_json_values(path: Path) -> None:
    stored = _Stored(path=path, paths=(path,), maybe=path)
    assert (
        _Stored.model_validate_json(stored.model_dump_json()),
        _Stored.model_validate(stored.model_dump(mode="json")),
    ) == (stored, stored)


def test_a_utf_8_path_is_stored_as_a_plain_path_is() -> None:
    assert (
        _Stored(path=UTF_8).model_dump_json(include={"path"})
        == _Plain(path=UTF_8).model_dump_json()
    )


def test_a_path_that_is_not_utf_8_is_stored_as_the_hex_of_its_bytes() -> None:
    assert _Stored(path=NOT_UTF_8).model_dump(mode="json")["path"] == {
        "bytes": b"/d/caf\xe9".hex()
    }
