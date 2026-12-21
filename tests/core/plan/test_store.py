import os
from typing import TYPE_CHECKING

import pytest

from beets_manager.core.plan.store import Damaged, Entry, ResultStore, path_key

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


@pytest.mark.parametrize(
    "name", ["release", os.fsdecode(b"caf\xe9")], ids=["text", "undecodable"]
)
def test_a_release_file_is_named_by_the_path_key(tmp_path: Path, name: str) -> None:
    release = tmp_path / name
    assert ResultStore(tmp_path / "store").path(release).stem == path_key(release)


def test_a_release_whose_path_is_not_utf_8_reads_back(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "store")
    release = tmp_path / os.fsdecode(b"caf\xe9")
    store.save(release, {"malware": ENTRY})
    assert store.load(release) == {"malware": ENTRY}


def test_a_cache_file_of_a_utf_8_release_keeps_its_bytes(tmp_path: Path) -> None:
    store = ResultStore(tmp_path / "store")
    release = tmp_path / "café"
    lines = [
        "{",
        '  "schema_version": 1,',
        f'  "release": "{release}",',
        '  "results": {',
        '    "malware": {',
        '      "version": "1",',
        '      "manifest": "m",',
        '      "inputs": "i",',
        '      "result": {',
        '        "status": "pass"',
        "      }",
        "    }",
        "  }",
        "}",
    ]
    earlier = "\n".join(lines).encode()
    file = store.path(release)
    file.parent.mkdir()
    _ = file.write_bytes(earlier)
    loaded = store.load(release)
    store.save(release, {"malware": ENTRY})
    assert (loaded, file.read_bytes()) == ({"malware": ENTRY}, earlier)
