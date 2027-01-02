from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from pathlib import Path

    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.core.config.store import SettingsStore
    from beets_manager.interfaces.web.appearance.selection import SelectionFile
    from beets_manager.interfaces.web.queue.io import ContextFactory
    from beets_manager.interfaces.web.queue.manager import ImportQueue


class ServerControl(Protocol):
    def stopping(self) -> bool:
        """Return whether the server is shutting down."""
        ...

    def restart(self) -> None:
        """Stop the server so that its service manager starts it again."""
        ...


@dataclass(frozen=True, slots=True)
class Services:
    """The services that every request of the web app shares."""

    runtime: BeetsRuntime
    contexts: ContextFactory
    control: ServerControl
    queue: ImportQueue
    settings: SettingsStore
    port: int
    selection: SelectionFile
    # The folder of the custom themes while appearance.themes_dir is not set.
    themes: Path
