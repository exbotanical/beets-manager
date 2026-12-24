import logging
import sys
from contextlib import ExitStack, nullcontext
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Self

from music_manager_runtime.cli import write_notice
from music_manager_runtime.logs import RedactingFilter
from music_manager_runtime.progress import (
    HeartbeatProgress,
    ProgressSink,
    ProgressState,
    RichProgress,
    print_plain,
    redraws_in_place,
    results_console,
)
from rich.console import Console

from beets_manager.common.dirs import APP_NAME
from beets_manager.core.cache.store import MeasurementCache
from beets_manager.core.lookup.sources import SOURCES
from beets_manager.workflows.console.prompts import ConsolePrompter

if TYPE_CHECKING:
    from collections.abc import Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path
    from types import TracebackType

    from music_manager_runtime.processes import ChildRegistry, CommandRunner
    from music_manager_runtime.signals import ShutdownController
    from rich.text import Text

    from beets_manager.actions.import_.questions import Prompter
    from beets_manager.common.dirs import BeetsManagerDirs
    from beets_manager.core.config.model import Settings
    from beets_manager.core.discs.databases import DiscDatabases
    from beets_manager.core.lookup.sources import MetadataSource
    from beets_manager.workflows.console.editor import Terminal

log = logging.getLogger(__name__)


@dataclass
class AppContext:
    """The services one command invocation shares; built once per process."""

    settings: Settings
    dirs: BeetsManagerDirs
    runner: CommandRunner
    children: ChildRegistry
    shutdown: ShutdownController
    # AccurateRip and CTDB, which verify the releases that fail the transcode check.
    disc_databases: DiscDatabases
    # The file whose settings the process loaded, or would load if it existed.
    config_file: Path
    verbose: bool = False
    quiet: bool = False
    search_path: str | None = None
    # The metadata sources that a lookup may use, if beets loads their plugins.
    sources: tuple[MetadataSource, ...] = SOURCES
    # The answers to questions; the console's standard input when None.
    answers: Prompter | None = None
    # Whether standard input is a terminal, which the import sheet's prompt needs.
    stdin: Terminal = field(default_factory=lambda: sys.stdin)
    redactor: RedactingFilter = field(default_factory=RedactingFilter)
    output: Console = field(default_factory=lambda: Console(soft_wrap=True))
    notices: Console = field(
        default_factory=lambda: Console(stderr=True, soft_wrap=True)
    )
    resources: ExitStack = field(default_factory=ExitStack)
    started: datetime = field(default_factory=lambda: datetime.now(UTC).astimezone())
    # The progress of every component, in place of a console's, when set.
    progress_state: ProgressState | None = None
    # Held by each file task of the checks, which contexts that share it share.
    file_slots: AbstractContextManager[object] = field(default_factory=nullcontext)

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
            self.output if self.quiet else results_console(self.output, self.notices)
        )
        print_plain(console, line)

    def emit_condensed(
        self, condensed: Sequence[str | Text], full: Sequence[str | Text]
    ) -> None:
        """Print ``full`` under ``verbose`` and ``condensed`` otherwise.

        The log file records each line of ``full`` either way.
        """
        for line in full:
            log.info("%s", line)
        for line in full if self.verbose else condensed:
            self.emit(line)

    def emit_verbose(self, line: str) -> None:
        """Print a result under ``verbose`` only; the log file records it either way."""
        self.emit_condensed((), (line,))

    def notify(self, message: str) -> None:
        """Print an informational notice, unless ``quiet``."""
        if not self.quiet:
            write_notice(self.notices, APP_NAME, message)

    def warn(self, message: str) -> None:
        """Print a warning or an error, which ``quiet`` keeps."""
        write_notice(self.notices, APP_NAME, message)

    def notify_detail(self, line: str) -> None:
        self.notices.out(line, highlight=False)

    def notify_detail_verbose(self, line: str) -> None:
        """Print a detail line under ``verbose`` only; the log file records it."""
        log.info("%s", line.strip())
        if self.verbose:
            self.notify_detail(line)

    @cached_property
    def cache(self) -> MeasurementCache:
        return self.resources.enter_context(MeasurementCache.open(self.dirs.cache_db))

    def prompter(self) -> Prompter:
        return self.answers or ConsolePrompter(self.notices)

    def progress(self) -> ProgressSink:
        if self.progress_state is not None:
            return self.progress_state
        if self.quiet:
            return ProgressState()
        if redraws_in_place(self.notices):
            return RichProgress(self.notices, prefix=APP_NAME, verbose=self.verbose)
        return HeartbeatProgress(
            self.notices.out,
            self.settings.output.heartbeat_seconds,
            prefix=APP_NAME,
            verbose=self.verbose,
        )
