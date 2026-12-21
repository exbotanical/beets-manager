from typing import TYPE_CHECKING

from music_manager_runtime.journal import Journal, JournalStore
from pydantic import TypeAdapter

from beets_manager.actions.import_.journal.events import Begin, JournalEvent

if TYPE_CHECKING:
    from pathlib import Path

EVENTS = TypeAdapter[JournalEvent](JournalEvent)

type AlbumJournal = Journal[JournalEvent]


def album_journals(directory: Path) -> JournalStore[JournalEvent]:
    return JournalStore(directory, EVENTS)


def begin_of(journal: AlbumJournal) -> Begin | None:
    """Return the begin record, the first of every journal written in full."""
    first = journal.events[0] if journal.events else None
    return first if isinstance(first, Begin) else None
