from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from beets_manager.core.plan.plan import Skipped as Unplanned
from beets_manager.workflows.identify import unmatched

if TYPE_CHECKING:
    from beets_manager.actions.import_.admission import Unchanged, Unreadable
    from beets_manager.actions.import_.apply import AlbumChanges
    from beets_manager.core.albums.album import AlbumImport
    from beets_manager.core.library.backend import ChosenFile
    from beets_manager.core.plan.plan import Verdict
    from beets_manager.interfaces.web.models import Section


@dataclass(frozen=True, slots=True)
class Choice:
    """How an album is imported: its category, its genres in order, and replacement."""

    category: str
    genres: tuple[str, ...]
    replace: bool


@dataclass(slots=True)
class Entry:
    """One job's release: its latest verdict, its overrides, and its album.

    ``overrides`` holds the justification of each overridden component, which is
    "" for completeness; ``album`` is set while the verdict is accepted, and
    ``refused`` says why an accepted release cannot be imported. ``stripped`` lists
    the tags outside the FLAC stream of each file that the import removes, and
    ``chosen`` where each file goes for the current choice.
    """

    planned: Verdict | Unplanned
    overrides: dict[str, str] = field(default_factory=dict[str, str])
    album: AlbumImport | None = None
    changes: AlbumChanges | None = None
    choice: Choice | None = None
    refused: Unchanged | Unreadable | None = None
    stripped: dict[Path, tuple[str, ...]] = field(
        default_factory=dict[Path, tuple[str, ...]]
    )
    chosen: tuple[ChosenFile, ...] = ()


def section(entry: Entry) -> Section:
    planned = entry.planned
    if isinstance(planned, Unplanned):
        return "failed"
    if planned.accepted and entry.album is not None:
        return "ready"
    return "unidentified" if unmatched(planned) else "failed"
