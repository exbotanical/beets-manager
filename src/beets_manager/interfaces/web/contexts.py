from contextlib import nullcontext
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from music_manager_runtime.processes import ChildRegistry, SubprocessRunner
from music_manager_runtime.progress import ProgressState
from music_manager_runtime.signals import ShutdownController
from rich.console import Console

from beets_manager.common.errors import NoAnswerError
from beets_manager.interfaces.web.queue.io import ContextIO
from beets_manager.interfaces.web.queue.log import QueueLog
from beets_manager.workflows.context import AppContext

if TYPE_CHECKING:
    from beets_manager.core.config.model import Settings
    from beets_manager.interfaces.web.queue.io import ContextFactory
    from beets_manager.interfaces.web.services import Services

UNANSWERED = "the web app answers no question in a terminal"


class Unanswered:
    """A prompter without answers: the web app asks its questions on its pages."""

    def ask(self, prompt: str) -> str:
        del prompt
        raise NoAnswerError(UNANSWERED)


def log_console(io: ContextIO) -> Console:
    """Return the console that prints to the queue's log as plain text.

    The page shows the log as text, so the console writes no escape sequence,
    whatever FORCE_COLOR or TTY_COMPATIBLE say.
    """
    return Console(file=io.log, soft_wrap=True, force_terminal=False, color_system=None)


def live_contexts(base: AppContext) -> ContextFactory:
    """Return a factory of contexts that share ``base``'s directories and sources.

    Each context prints to the queue's log, reports progress to its job's state,
    shares the file slots of the queue, and runs its tools as its own children.
    """

    def context(io: ContextIO) -> AppContext:
        children = ChildRegistry()
        console = log_console(io)
        return AppContext(
            settings=io.settings,
            dirs=base.dirs,
            runner=SubprocessRunner(children),
            children=children,
            shutdown=io.shutdown,
            disc_databases=base.disc_databases,
            config_file=base.config_file,
            search_path=base.search_path,
            sources=base.sources,
            answers=Unanswered(),
            redactor=base.redactor,
            output=console,
            notices=console,
            started=io.started,
            progress_state=io.progress,
            file_slots=io.file_slots,
        )

    return context


def request_context(services: Services, settings: Settings) -> AppContext:
    """Return a context for one request, which runs no tool and prints to no one."""
    io = ContextIO(
        settings,
        ShutdownController(lambda _: None),
        QueueLog(),
        ProgressState(),
        datetime.now(UTC).astimezone(),
        nullcontext(),
    )
    return services.contexts(io)
