from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from music_manager_runtime.transaction import Recovery

from beets_manager.importing.phase import AlbumState
from beets_manager.importing.transaction import PHASES
from beets_manager.journal.journal import begin_of

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.journal import JournalStore
    from music_manager_runtime.transaction import Outcome, Phases, Recovered

    from beets_manager.importing.phase import AlbumRun, AlbumServices
    from beets_manager.journal.events import JournalEvent
    from beets_manager.journal.journal import AlbumJournal


@dataclass(frozen=True, slots=True)
class RecoveredAlbum:
    folder: Path
    outcome: Outcome


def _no_fault() -> None:
    pass


@dataclass(frozen=True, slots=True)
class AlbumRecovery:
    """Settles every album an earlier process left between begin and done.

    It runs under the mutation lock, before the locked command does anything else.
    """

    journals: JournalStore[JournalEvent]
    services: AlbumServices
    phases: Phases[AlbumRun, AlbumState] = PHASES
    fault: Callable[[], None] = _no_fault

    def recover_all(self) -> list[RecoveredAlbum]:
        restore = partial(_restore, self.services)
        recovery = Recovery(
            self.journals, self.phases, restore, self.fault, self._notify
        )
        return [
            RecoveredAlbum(settled.state.folder, settled.outcome)
            for settled in recovery.recover_all()
        ]

    def _notify(self, settled: Recovered[AlbumState]) -> None:
        self.services.notify(settled_notice(settled.outcome, settled.state.folder))


def settled_notice(outcome: Outcome, folder: Path) -> str:
    return f"{outcome} the interrupted earlier import of {folder}"


def _restore(services: AlbumServices, journal: AlbumJournal) -> AlbumState | None:
    # A journal without a begin record stopped while its first record was written.
    return None if begin_of(journal) is None else AlbumState(services, journal)
