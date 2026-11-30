from pathlib import Path

import pytest

from beets_manager.journal.events import Committed, Snapshot
from beets_manager.journal.journal import AlbumJournal, JournalStore
from beets_manager.library.backend import ItemWritten
from beets_manager.runtime.errors import JournalError
from beets_manager.runtime.metrics import MetricsRecorder

EVENTS = (Snapshot(files=(Path("/d/01.flac"),)), ItemWritten(item_id=3))


def _write(tmp_path: Path) -> AlbumJournal:
    metrics = MetricsRecorder(1)
    journal = JournalStore(tmp_path).create("plan-1", metrics=metrics)
    for event in EVENTS:
        journal.append(event)
    return journal


@pytest.mark.parametrize(
    ("tail", "expected"),
    [
        (b"", EVENTS),
        (b'{"kind": "commit", "album_', EVENTS),
        (b'{"kind": "commit", "album_id": 1}\n', (*EVENTS, Committed(album_id=1))),
    ],
)
def test_load_ignores_a_torn_final_record(
    tmp_path: Path, tail: bytes, expected: tuple[object, ...]
) -> None:
    journal = _write(tmp_path)
    with journal.path.open("ab") as handle:
        _ = handle.write(tail)
    assert AlbumJournal.load(journal.path).events == expected


def test_load_refuses_a_damaged_earlier_record(tmp_path: Path) -> None:
    journal = _write(tmp_path)
    _ = journal.path.write_bytes(b"{torn\n" + journal.path.read_bytes())
    with pytest.raises(JournalError):
        _ = AlbumJournal.load(journal.path)


def test_a_plan_has_one_journal(tmp_path: Path) -> None:
    _ = _write(tmp_path)
    with pytest.raises(JournalError):
        _ = JournalStore(tmp_path).create("plan-1")


def test_pending_lists_journals_until_deleted(tmp_path: Path) -> None:
    store = JournalStore(tmp_path / "journal")
    before = store.pending()
    journal = _write(store.directory)
    during = [path.name for path in store.pending()]
    journal.delete()
    assert (before, during, store.pending(), journal.begin, journal.committed) == (
        [],
        ["plan-1.jsonl"],
        [],
        None,
        False,
    )
