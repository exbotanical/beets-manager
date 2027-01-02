from pathlib import Path
from typing import TYPE_CHECKING, Annotated

import uvicorn
from cyclopts import App, Parameter
from cyclopts.validators import Number
from music_manager_runtime.errors import UsageError
from music_manager_runtime.priority import worker_count

import beets_manager.interfaces.web
from beets_manager.core.config.store import SettingsStore
from beets_manager.interfaces.web.app import create_app
from beets_manager.interfaces.web.appearance.selection import SelectionFile
from beets_manager.interfaces.web.contexts import live_contexts
from beets_manager.interfaces.web.queue.io import QueueDependencies
from beets_manager.interfaces.web.queue.manager import ImportQueue
from beets_manager.interfaces.web.security import own_hosts, own_origins
from beets_manager.interfaces.web.services import Services
from beets_manager.workflows.codes import ExitCode
from beets_manager.workflows.context import AppContext
from beets_manager.workflows.library import beets_runtime
from beets_manager.workflows.session import import_overlay

if TYPE_CHECKING:
    from fastapi import FastAPI

app = App(name="serve")

STATIC = Path(beets_manager.interfaces.web.__file__).parent / "static"
HOST = "127.0.0.1"
# How long a stop waits for open connections to close. A page's event stream can
# reconnect on a kept-alive connection while uvicorn shuts its connections down, and
# that connection then stays open until the browser closes it.
GRACEFUL_SHUTDOWN_SECONDS = 3
NOT_BUILT = (
    "the web app is not built; in the source tree, run"
    " npm --prefix web ci && npm --prefix web run build"
)


class UvicornControl:
    """Tells the web app whether the server stops, and stops it to restart."""

    def __init__(self) -> None:
        self.restarting: bool = False
        self._server: uvicorn.Server | None = None

    def bind(self, server: uvicorn.Server) -> None:
        self._server = server

    def stopping(self) -> bool:
        return self._server is not None and self._server.should_exit

    def restart(self) -> None:
        self.restarting = True
        if self._server is not None:
            self._server.should_exit = True


def server_config(web: FastAPI, port: int) -> uvicorn.Config:
    """Return the server's configuration: 127.0.0.1 only, with no proxy headers.

    A stop waits at most GRACEFUL_SHUTDOWN_SECONDS for open connections.
    """
    return uvicorn.Config(
        web,
        host=HOST,
        port=port,
        proxy_headers=False,
        server_header=False,
        log_config=None,
        timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
    )


@app.default
def serve(
    *,
    port: Annotated[int | None, Parameter(validator=Number(gte=1, lte=65535))] = None,
    ctx: Annotated[AppContext, Parameter(parse=False)],
) -> ExitCode:
    """Serve the web app on 127.0.0.1 at --port or web.port until a signal stops it.

    The app answers at 127.0.0.1, localhost, and web.host, and has no
    authentication: any process on this computer can use it. A Settings change to
    [beets] or [lookup] stops the server with exit code 75, for its service manager
    to start it again.

    Parameters
    ----------
    port
        The port to listen on in place of web.port.
    ctx
        The services of this invocation.

    """
    return serve_from(ctx, STATIC, port)


def serve_from(ctx: AppContext, static: Path, port: int | None) -> ExitCode:
    """Serve the web app whose built pages are in ``static``.

    The server listens on ``port``, or on web.port when ``port`` is None.
    """
    if not (static / "index.html").is_file():
        raise UsageError(NOT_BUILT)
    runtime = beets_runtime(ctx, import_overlay(ctx))
    control = UvicornControl()
    contexts = live_contexts(ctx)
    settings = SettingsStore(ctx.config_file)
    queue = ImportQueue(
        QueueDependencies(runtime, contexts, settings),
        worker_count(ctx.settings.resources),
    )
    services = Services(
        runtime=runtime,
        contexts=contexts,
        control=control,
        queue=queue,
        settings=settings,
        port=ctx.settings.web.port if port is None else port,
        selection=SelectionFile(ctx.dirs.appearance_selection),
        themes=ctx.dirs.themes,
    )
    host = ctx.settings.web.host
    web = create_app(
        services, static, own_origins(services.port, host), own_hosts(host)
    )
    return serve_app(web, services, control)


def serve_app(web: FastAPI, services: Services, control: UvicornControl) -> ExitCode:
    """Serve ``web`` until a signal or a restart stops it, then close the queue."""
    server = uvicorn.Server(server_config(web, services.port))
    control.bind(server)
    server.run()
    services.queue.close()
    return ExitCode.RESTART if control.restarting else ExitCode.OK
