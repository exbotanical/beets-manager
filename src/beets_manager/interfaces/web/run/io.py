from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

    from music_manager_runtime.progress import ProgressState
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.core.config.model import Settings
    from beets_manager.core.config.store import SettingsStore
    from beets_manager.interfaces.web.run.log import RunLog
    from beets_manager.workflows.context import AppContext


@dataclass(frozen=True, slots=True)
class RunIO:
    """What a context of the web app reads its settings from and writes to."""

    settings: Settings
    shutdown: ShutdownController
    log: RunLog
    progress: ProgressState


type ContextFactory = Callable[[RunIO], AppContext]


@dataclass(frozen=True, slots=True)
class RunDependencies:
    """What a run uses beside its releases: beets, its contexts, and config.toml."""

    runtime: BeetsRuntime
    contexts: ContextFactory
    settings: SettingsStore
