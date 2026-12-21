import re
from datetime import UTC, datetime
from functools import partial
from io import StringIO
from typing import TYPE_CHECKING

from music_manager_runtime.cli import write_notice
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import fake_tools
from rich.console import Console

from beets_manager.common.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.common.tools import Tool
from beets_manager.workflows.context import AppContext
from tests.core.discs.fakes import UnreachableDiscDatabases
from tests.editor import EditingPrompter, Pipe, Tty
from tests.fakes import PipedRunner, version_recordings
from tests.settings import isolated_settings
from tests.sources import TEST_SOURCES

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from music_manager_runtime.testing import Recording

    from beets_manager.core.config.model import Settings
    from beets_manager.core.discs.databases import DiscDatabases
    from beets_manager.core.lookup.sources import MetadataSource
    from beets_manager.workflows.codes import ExitCode

type Recordings = Sequence[tuple[tuple[str, ...], Recording]]

ALL_TOOLS = frozenset(Tool)
DISC_SETTING = "check.transcode_disc_verification"
NO_DISCS = f"{DISC_SETTING} = false"
WORKERS_SETTING = "resources.workers"
TWO_WORKERS = f"{WORKERS_SETTING} = 2"


class Harness:
    """Runs a command function with services that write to memory and fake tools."""

    def __init__(
        self,
        tmp_path: Path,
        *config: str,
        quiet: bool = False,
        verbose: bool = False,
        tools: Iterable[Tool] = ALL_TOOLS,
        share_on_import: bool = False,
    ) -> None:
        self.quiet: bool = quiet
        # The registry of the metadata sources.
        self.sources: tuple[MetadataSource, ...] = TEST_SOURCES
        self.verbose: bool = verbose
        self.output: StringIO = StringIO()
        self.notices: StringIO = StringIO()
        state = tmp_path / "state"
        sharing = f"import.share_on_import = {str(share_on_import).lower()}"
        # The disc databases verify no transcode failure unless ``config`` sets it.
        discs = [] if any(DISC_SETTING in line for line in config) else [NO_DISCS]
        # Two workers unless ``config`` sets the count.
        workers = (
            [] if any(WORKERS_SETTING in line for line in config) else [TWO_WORKERS]
        )
        self.settings: Settings = isolated_settings(
            tmp_path, *workers, sharing, *discs, *config
        )
        self.disc_databases: DiscDatabases = UnreachableDiscDatabases()
        self.dirs: BeetsManagerDirs = BeetsManagerDirs(
            state, state, state, state, state
        )
        # The file that isolated_settings wrote.
        self.config_file: Path = tmp_path / "config.toml"
        self._search_path: str = fake_tools(tmp_path / "bin", tools)
        self.prompter: EditingPrompter = EditingPrompter([], [])
        self.meanwhile: Callable[[], None] = lambda: None
        self.started: datetime = datetime.now(UTC).astimezone()

    def run(
        self,
        command: Callable[[AppContext], ExitCode],
        recordings: Recordings = (),
        answers: Sequence[str] = (),
        edits: Sequence[str | None] = (),
        *,
        terminal: bool = True,
    ) -> ExitCode:
        """Run ``command``; the sheet gets ``edits`` in turn, then q.

        ``meanwhile`` runs at each of the sheet's prompts.
        """
        self.prompter = EditingPrompter(list(answers), list(edits), self.meanwhile)
        notices = Console(file=self.notices, soft_wrap=True)
        context = AppContext(
            settings=self.settings,
            dirs=self.dirs,
            runner=PipedRunner([*recordings, *version_recordings()]),
            children=ChildRegistry(),
            shutdown=ShutdownController(partial(write_notice, notices, APP_NAME)),
            disc_databases=self.disc_databases,
            config_file=self.config_file,
            search_path=self._search_path,
            sources=self.sources,
            output=Console(file=self.output, soft_wrap=True),
            notices=notices,
            quiet=self.quiet,
            verbose=self.verbose,
            answers=self.prompter,
            stdin=Tty() if terminal else Pipe(),
            started=self.started,
        )
        with context:
            return command(context)

    @property
    def search_path(self) -> str:
        """Return the search path on which only the fake tools resolve."""
        return self._search_path

    def clear_output(self) -> None:
        self.output = StringIO()

    def output_lines(self) -> list[str]:
        return self.output.getvalue().splitlines()

    def notice_lines(self) -> list[str]:
        return re.sub(
            r" in \d+\.\d s;", " in T s;", self.notices.getvalue()
        ).splitlines()
