import logging
import sys
import time
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Annotated

from cyclopts import CycloptsError, Parameter
from music_manager_runtime.errors import AppError
from music_manager_runtime.logs import LoggingSession, RedactingFilter
from music_manager_runtime.priority import lower_priority
from music_manager_runtime.processes import ChildRegistry, SubprocessRunner
from music_manager_runtime.signals import ShutdownController, register_stack_dump
from rich.console import Console

from beets_manager.cli.app import app
from beets_manager.cli.codes import ExitCode, exit_code_for
from beets_manager.cli.context import AppContext, write_notice
from beets_manager.config.loader import load_settings
from beets_manager.dirs import APP_NAME, BeetsManagerDirs

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from beets_manager.config.model import Settings

log = logging.getLogger(__name__)

CONTEXT_PARAMETER = "ctx"


@app.meta.default
def launch(
    *tokens: Annotated[str, Parameter(show=False, allow_leading_hyphen=True)],
    config: Path | None = None,
    verbose: Annotated[bool, Parameter(name=["--verbose", "-v"], negative=())] = False,
    quiet: Annotated[bool, Parameter(name=["--quiet", "-q"], negative=())] = False,
) -> ExitCode:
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
    settings = _load(config, dirs)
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
        shutdown=ShutdownController(partial(write_notice, notices)),
        verbose=verbose,
        quiet=quiet,
        notices=notices,
        redactor=redactor,
    )
    register_stack_dump()
    echo = partial(write_notice, notices) if verbose else None
    with (
        context.shutdown.installed(),
        LoggingSession(settings.logging, dirs.log_file, redactor, echo),
        context,
    ):
        injected = {CONTEXT_PARAMETER: context} if CONTEXT_PARAMETER in ignored else {}
        return _invoke(
            lambda: command(*bound.args, **bound.kwargs, **injected),  # pyright: ignore[reportAny]
            tokens,
            context,
        )


def main(argv: Sequence[str] | None = None) -> None:
    # cyclopts exits with the ExitCode that ``launch`` returns.
    try:
        app.meta(
            sys.argv[1:] if argv is None else argv,
            exit_on_error=False,
            result_action="sys_exit",
        )
    except CycloptsError:
        sys.exit(ExitCode.USAGE)
    except AppError as error:
        write_notice(Console(stderr=True, soft_wrap=True), str(error))
        sys.exit(exit_code_for(error))


def _load(config: Path | None, dirs: BeetsManagerDirs) -> Settings:
    if config is not None:
        return load_settings(config)
    return load_settings(dirs.config_file if dirs.config_file.is_file() else None)


def _invoke(
    command: Callable[[], object], tokens: Sequence[str], context: AppContext
) -> ExitCode:
    started = time.monotonic()
    log.info("start %s", list(tokens))
    try:
        result = command()
        code = result if isinstance(result, ExitCode) else ExitCode.OK
    except AppError as error:
        context.warn(str(error))
        code = exit_code_for(error)
    except OSError as error:
        context.warn(str(error))
        code = ExitCode.USAGE
    except Exception as error:
        log.exception("unexpected error")
        name = type(error).__name__
        context.warn(f"unexpected {name}; its traceback is in {context.dirs.log_file}")
        code = ExitCode.FAILURE
    log.info("exit %d after %.3f s", code, time.monotonic() - started)
    return code
