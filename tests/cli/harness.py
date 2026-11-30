import re
from functools import partial
from io import StringIO
from typing import TYPE_CHECKING

from music_manager_runtime.cli import write_notice
from music_manager_runtime.processes import ChildRegistry
from music_manager_runtime.signals import ShutdownController
from rich.console import Console

from beets_manager.cli.context import AppContext
from beets_manager.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.tools import Tool
from tests.fakes import RecordedRunner, ScriptedPrompter, version_recordings
from tests.settings import isolated_settings

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from pathlib import Path

    from beets_manager.cli.codes import ExitCode
    from beets_manager.config.model import Settings
    from tests.fakes import Recording

type Recordings = Sequence[tuple[tuple[str, ...], Recording]]

ALL_TOOLS = frozenset(Tool)


class Harness:
    """Runs a command function with services that write to memory and fake tools."""

    def __init__(
        self,
        tmp_path: Path,
        *config: str,
        quiet: bool = False,
        tools: Iterable[Tool] = ALL_TOOLS,
    ) -> None:
        self.quiet: bool = quiet
        self.output: StringIO = StringIO()
        self.notices: StringIO = StringIO()
        state = tmp_path / "state"
        self.settings: Settings = isolated_settings(
            tmp_path, "resources.workers = 2", *config
        )
        self.dirs: BeetsManagerDirs = BeetsManagerDirs(
            state, state, state, state, state
        )
        self._bin: Path = tmp_path / "bin"
        self._bin.mkdir()
        for tool in tools:
            (self._bin / tool).touch(mode=0o755)

    def run(
        self,
        command: Callable[[AppContext], ExitCode],
        recordings: Recordings = (),
        answers: Sequence[str] = (),
    ) -> ExitCode:
        notices = Console(file=self.notices, soft_wrap=True)
        context = AppContext(
            settings=self.settings,
            dirs=self.dirs,
            runner=RecordedRunner([*recordings, *version_recordings()]),
            children=ChildRegistry(),
            shutdown=ShutdownController(partial(write_notice, notices, APP_NAME)),
            search_path=str(self._bin),
            output=Console(file=self.output, soft_wrap=True),
            notices=notices,
            quiet=self.quiet,
            answers=ScriptedPrompter(list(answers)),
        )
        with context:
            return command(context)

    def clear_output(self) -> None:
        self.output = StringIO()

    def output_lines(self) -> list[str]:
        return self.output.getvalue().splitlines()

    def notice_lines(self) -> list[str]:
        return re.sub(
            r" in \d+\.\d s;", " in T s;", self.notices.getvalue()
        ).splitlines()
