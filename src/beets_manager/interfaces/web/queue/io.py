from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager
    from datetime import datetime

    from music_manager_runtime.progress import ProgressState
    from music_manager_runtime.signals import ShutdownController

    from beets_manager.adapters.beets.runtime import BeetsRuntime
    from beets_manager.core.config.model import Settings
    from beets_manager.core.config.store import SettingsStore
    from beets_manager.interfaces.web.queue.log import QueueLog
    from beets_manager.workflows.context import AppContext


@dataclass(frozen=True, slots=True)
class ContextIO:
    """What a context of the web app reads its settings from and writes to.

    ``started`` names the folder in paths.replaced of each album that it replaces;
    ``file_slots`` is held by each file task of its checks.
    """

    settings: Settings
    shutdown: ShutdownController
    log: QueueLog
    progress: ProgressState
    started: datetime
    file_slots: AbstractContextManager[object]


type ContextFactory = Callable[[ContextIO], AppContext]


@dataclass(frozen=True, slots=True)
class QueueDependencies:
    """What the import queue uses beside its jobs: beets, its contexts, config.toml."""

    runtime: BeetsRuntime
    contexts: ContextFactory
    settings: SettingsStore
