import io
import sys
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import Parameter
from music_manager_runtime.cli import Invoker, run_meta, write_notice
from music_manager_runtime.logs import LoggingSession, RedactingFilter
from music_manager_runtime.priority import lower_priority
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner
from music_manager_runtime.signals import ShutdownController, register_stack_dump
from rich.console import Console

from beets_manager.adapters.discs.remote import HttpsDiscDatabases
from beets_manager.common.dirs import APP_NAME, BeetsManagerDirs
from beets_manager.core.config.loader import load_chosen_settings
from beets_manager.interfaces.cli.app import app
from beets_manager.workflows.codes import EXIT_CODES
from beets_manager.workflows.context import AppContext

if TYPE_CHECKING:
    from collections.abc import Sequence

CONTEXT_PARAMETER = "ctx"


@app.meta.default
def launch(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    config: Path | None = None,
    verbose: Annotated[bool, Parameter(name=["--verbose", "-v"], negative=())] = False,
    quiet: Annotated[bool, Parameter(name=["--quiet", "-q"], negative=())] = False,
) -> int:
    """Run a command with the global options.

    Parameters
    ----------
    tokens
        The command and its arguments.
    config
        The configuration file; defaults to config.toml in the XDG config directory.
    verbose
        Print a line for each file done, and one for each warning or error logged.
    quiet
        Print only warnings and errors: no progress, heartbeat, or other notices.

    """
    dirs = BeetsManagerDirs.for_app(APP_NAME)
    settings = load_chosen_settings(config, dirs.config_file)
    lower_priority(settings.resources)
    # Parsing imports the command module, and with it numpy, whose threads inherit
    # the lowered priority.
    command, bound, ignored = app.parse_args(tokens, exit_on_error=False)
    children = ChildRegistry()
    notices = Console(stderr=True, soft_wrap=True)
    redactor = RedactingFilter()
    context = AppContext(
        settings=settings,
        dirs=dirs,
        runner=SubprocessRunner(children),
        children=children,
        shutdown=ShutdownController(partial(write_notice, notices, APP_NAME)),
        disc_databases=HttpsDiscDatabases(),
        config_file=config if config is not None else dirs.config_file,
        verbose=verbose,
        quiet=quiet,
        notices=notices,
        redactor=redactor,
    )
    register_stack_dump()
    echo = partial(write_notice, notices, APP_NAME) if verbose else None
    invoker = Invoker(EXIT_CODES, context.warn, dirs.log_file, context.shutdown)
    with (
        context.shutdown.installed(),
        LoggingSession(settings.logging, dirs.log_file, redactor, echo),
        context,
    ):
        injected = {CONTEXT_PARAMETER: context} if CONTEXT_PARAMETER in ignored else {}
        return invoker.invoke(
            lambda: command(*bound.args, **bound.kwargs, **injected),  # pyright: ignore[reportAny]
            tokens,
        )


def main(argv: Sequence[str] | None = None) -> None:
    write_raw_names()
    notices = Console(stderr=True, soft_wrap=True)
    arguments = sys.argv[1:] if argv is None else argv
    sys.exit(
        run_meta(app, arguments, codes=EXIT_CODES, notices=notices, prefix=APP_NAME)
    )


def write_raw_names() -> None:
    """Have the standard streams write each byte of a name that is not UTF-8.

    A path that is not UTF-8 holds lone surrogates, which a UTF-8 stream refuses;
    surrogateescape writes them as the name's own bytes, as ``ls`` shows them.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="surrogateescape")
