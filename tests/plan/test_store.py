from typing import TYPE_CHECKING

import pytest

from beets_manager.plan.store import Damaged, Entry, ResultStore

if TYPE_CHECKING:
    from pathlib import Path

ENTRY = Entry(version="1", manifest="m", inputs="i", result={"status": "pass"})


def test_a_saved_entry_reads_back_and_is_removed(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "store")
    release = tmp_path / "release"
    store.save(release, {"malware": ENTRY})
    loaded = store.load(release)
    store.remove(release)
    assert (loaded, store.load(release)) == ({"malware": ENTRY}, {})


@pytest.mark.parametrize(
    "content",
    [b"not json", b'{"schema_version": 1, "release": "/x", "results": {}}'],
    ids=["unreadable", "another-release"],
)
def test_a_file_that_does_not_fit_its_release_is_damaged(
    tmp_path: Path, content: bytes
) -> None:
    store = ResultStore(tmp_path / "store")
    release = tmp_path / "release"
    file = store.path(release)
    file.parent.mkdir()
    _ = file.write_bytes(content)
    assert store.load(release) == Damaged(file)


def test_each_release_has_its_own_file(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "store")
    store.save(tmp_path / "one", {"malware": ENTRY})
    _ = store.path(tmp_path / "two").write_bytes(b"damaged")
    assert (store.load(tmp_path / "one"), store.load(tmp_path / "three")) == (
        {"malware": ENTRY},
        {},
    )
