from contextlib import ExitStack
from dataclasses import dataclass, field
from functools import cached_property
from typing import TYPE_CHECKING, Self

from music_manager_runtime.logs import RedactingFilter
from rich.console import Console

from beets_manager.cache.legacy import LegacyTsvImporter
from beets_manager.cache.store import MeasurementCache
from beets_manager.cli.prompts import ConsolePrompter
from beets_manager.dirs import APP_NAME
from beets_manager.runtime.progress import (
    HeartbeatProgress,
    ProgressSink,
    ProgressState,
    RichProgress,
)

if TYPE_CHECKING:
    from types import TracebackType

    from music_manager_runtime.processes import ChildRegistry, CommandRunner
    from music_manager_runtime.signals import ShutdownController
    from rich.text import Text

    from beets_manager.config.model import Settings
    from beets_manager.dirs import BeetsManagerDirs
    from beets_manager.importing.questions import Prompter


def write_notice(console: Console, message: str) -> None:
    console.out(f"{APP_NAME}: {message}", highlight=False)


@dataclass
class AppContext:
    """The services one command invocation shares; built once per process."""

    settings: Settings
    dirs: BeetsManagerDirs
    runner: CommandRunner
    children: ChildRegistry
    shutdown: ShutdownController
    verbose: bool = False
    quiet: bool = False
    search_path: str | None = None
    # The answers to questions; the console's standard input when None.
    answers: Prompter | None = None
    redactor: RedactingFilter = field(default_factory=RedactingFilter)
    output: Console = field(default_factory=lambda: Console(soft_wrap=True))
    notices: Console = field(
        default_factory=lambda: Console(stderr=True, soft_wrap=True)
    )
    resources: ExitStack = field(default_factory=ExitStack)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.resources.close()

    def emit(self, line: str | Text) -> None:
        """Print a result; a styled ``Text`` keeps its colour only on a terminal.

        When progress is shown live and stdout is a terminal as well, the line goes
        through the progress console, which prints it above a live display.
        """
        console = (
            self.notices
            if self._live_progress() and self.output.is_terminal
            else self.output
        )
        console.print(line, markup=False, highlight=False, emoji=False)

    def notify(self, message: str) -> None:
        """Print an informational notice, unless ``quiet``."""
        if not self.quiet:
            write_notice(self.notices, message)

    def warn(self, message: str) -> None:
        """Print a warning or an error, which ``quiet`` keeps."""
        write_notice(self.notices, message)

    def notify_detail(self, line: str) -> None:
        self.notices.out(line, highlight=False)

    @cached_property
    def cache(self) -> MeasurementCache:
        cache = self.resources.enter_context(MeasurementCache.open(self.dirs.cache_db))
        tsv = self.settings.paths.legacy_check_cache
        _ = LegacyTsvImporter(cache, tsv).import_once()
        return cache

    def prompter(self) -> Prompter:
        return self.answers or ConsolePrompter(self.notices)

    def progress(self) -> ProgressSink:
        if self.quiet:
            return ProgressState()
        if self._live_progress():
            return RichProgress(self.notices, prefix=APP_NAME, verbose=self.verbose)
        return HeartbeatProgress(
            self.notices.out,
            self.settings.output.heartbeat_seconds,
            prefix=APP_NAME,
            verbose=self.verbose,
        )

    def _live_progress(self) -> bool:
        # A dumb terminal cannot move the cursor, so it gets heartbeat lines.
        notices = self.notices
        return not self.quiet and notices.is_terminal and not notices.is_dumb_terminal
