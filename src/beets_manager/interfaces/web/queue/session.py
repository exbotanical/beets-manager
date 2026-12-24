from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from beets_manager.core.library.backend import AlbumImporter, LibraryBackend
    from beets_manager.core.lookup.sources import Sources
    from beets_manager.interfaces.web.queue.lookups import LookupLane


@dataclass(frozen=True, slots=True)
class QueueSession:
    """What every job of the queue shares: the sources, the live library, the lookups.

    beets keeps one database connection per thread of the live library, and runs
    one transaction at a time, so each lane of the queue uses it from its own
    threads.
    """

    sources: Sources
    library: LibraryBackend
    importer: AlbumImporter
    lookups: LookupLane
