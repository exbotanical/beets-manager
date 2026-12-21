from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from music_manager_runtime.transaction import Outcome, Recovery

from beets_manager.actions.import_.journal.journal import begin_of
from beets_manager.actions.import_.phase import AlbumState
from beets_manager.actions.import_.transaction import PHASES

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from music_manager_runtime.journal import JournalStore
    from music_manager_runtime.transaction import Phases, Recovered

    from beets_manager.actions.import_.journal.events import JournalEvent
    from beets_manager.actions.import_.journal.journal import AlbumJournal
    from beets_manager.actions.import_.phase import AlbumRun, AlbumServices


@dataclass(frozen=True, slots=True)
class RecoveredAlbum:
    """An album that recovery settled, from the release folder ``folder``.

    A completed album has ``album``, its library folder, and ``replaced``, the
    library folder of the album that it replaced, when it replaced one.
    """

    folder: Path
    outcome: Outcome
    album: Path | None = None
    replaced: Path | None = None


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
        return [self._recovered(settled) for settled in recovery.recover_all()]

    def _recovered(self, settled: Recovered[AlbumState]) -> RecoveredAlbum:
        state = settled.state
        if settled.outcome is not Outcome.COMPLETED:
            return RecoveredAlbum(state.folder, settled.outcome)
        record = self.services.library.album(state.album_id)
        replacement = state.begin.replacement
        return RecoveredAlbum(
            state.folder,
            settled.outcome,
            None if record is None else record.path,
            None if replacement is None else replacement.folder,
        )

    def _notify(self, settled: Recovered[AlbumState]) -> None:
        self.services.notify(settled_notice(settled.outcome, settled.state.folder))


def settled_notice(outcome: Outcome, folder: Path) -> str:
    return f"{outcome} the interrupted earlier import of {folder}"


def _restore(services: AlbumServices, journal: AlbumJournal) -> AlbumState | None:
    # A journal without a begin record stopped while its first record was written.
    return None if begin_of(journal) is None else AlbumState(services, journal)
