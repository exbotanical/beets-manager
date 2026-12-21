from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from beets_manager.interfaces.web.run.io import RunDependencies

if TYPE_CHECKING:
    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.core.config.store import SettingsStore
    from beets_manager.interfaces.web.run.io import ContextFactory
    from beets_manager.interfaces.web.run.manager import RunManager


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
    runs: RunManager
    settings: SettingsStore
    port: int

    @property
    def run_dependencies(self) -> RunDependencies:
        return RunDependencies(self.runtime, self.contexts, self.settings)
