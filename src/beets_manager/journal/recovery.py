import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from beets_manager.importing.phase import AlbumState
from beets_manager.importing.transaction import PHASES, Outcome, settle
from beets_manager.journal.journal import AlbumJournal

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from beets_manager.importing.phase import AlbumServices, Phase
    from beets_manager.journal.journal import JournalStore

log = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RecoveredAlbum:
    folder: Path
    outcome: Outcome


def _no_fault() -> None:
    pass


@dataclass(frozen=True, slots=True)
class Recovery:
    """Settles every album an earlier process left between begin and done.

    It runs under the mutation lock, before the locked command does anything else.
    """

    journals: JournalStore
    services: AlbumServices
    phases: Sequence[Phase] = PHASES
    fault: Callable[[], None] = _no_fault

    def recover_all(self) -> list[RecoveredAlbum]:
        recovered: list[RecoveredAlbum] = []
        for path in self.journals.pending():
            journal = AlbumJournal.load(path, self.fault)
            if journal.begin is None:
                # The process stopped while it wrote the first record: nothing began.
                log.info("removing %s, which records nothing", path)
                journal.delete()
                continue
            album = AlbumState(self.services, journal)
            outcome = settle(album, self.phases)
            log.info("recovery: %s %s", outcome, album.folder)
            self.services.notify(f"{outcome} {album.folder}")
            recovered.append(RecoveredAlbum(album.folder, outcome))
        return recovered
