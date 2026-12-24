"""Serves the built pages and the API on the fixture environment for web/e2e.

``python -m tests.interfaces.web.e2e STATIC [CONFIG ...]`` builds the environment of
``tests.interfaces.web.fixtures`` with each CONFIG line in a new temporary directory,
which it deletes when it stops. It listens on a port of 127.0.0.1 that the system
assigns, writes one JSON line with the origin and the config.toml path to standard
output, and serves the pages in STATIC until SIGTERM. ``PUT /e2e/gates`` pauses
the jobs at a phase, and ``GET /e2e/albums`` lists the library's albums.
"""

import dataclasses
import json
import logging
import socket
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import uvicorn
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import isolate_environment
from pydantic import TypeAdapter

from beets_manager.interfaces.cli.commands.serve import (
    HOST,
    UvicornControl,
    server_config,
)
from beets_manager.interfaces.web.app import create_app
from beets_manager.interfaces.web.security import own_hosts, own_origins
from tests.beets_env import BeetsEnv
from tests.interfaces.web.fixtures import environment
from tests.interfaces.web.gates import (
    Gates,
    gated_contexts,
    gates_router,
    library_router,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

# The address of a socket of the AF_INET family.
_ADDRESS = TypeAdapter(tuple[str, int])


def main(argv: Sequence[str]) -> int:
    static, *config = argv
    logging.basicConfig(level=logging.WARNING)
    # Records the signal that uvicorn raises again once it has stopped, which would
    # otherwise end the process before it deletes the directory.
    signals = ShutdownController(lambda _: None)
    with (
        signals.installed(),
        tempfile.TemporaryDirectory(prefix="beets-manager-e2e-") as directory,
        pytest.MonkeyPatch.context() as patch,
        socket.socket() as listener,
    ):
        listener.bind((HOST, 0))
        listener.listen()
        port = _port(listener)
        root = Path(directory)
        isolate_environment(patch, root)
        env = BeetsEnv.create(root, patch, root / "template.db")
        web = environment(env, root, f"web.port = {port}", *config).web
        control = UvicornControl()
        gates = Gates(control.stopping)
        services = dataclasses.replace(
            web.services(gated_contexts(web.context, gates)),
            control=control,
            port=port,
        )
        host = services.settings.load().web.host
        app = create_app(
            services, Path(static), own_origins(port, host), own_hosts(host)
        )
        app.include_router(gates_router(gates))
        app.include_router(library_router(env))
        ready = {"origin": f"http://{HOST}:{port}", "config": str(web.config_file)}
        _ = sys.stdout.write(json.dumps(ready) + "\n")
        _ = sys.stdout.flush()
        server = uvicorn.Server(server_config(app, port))
        control.bind(server)
        server.run(sockets=[listener])
        services.queue.close()
    return 0


def _port(listener: socket.socket) -> int:
    _, port = _ADDRESS.validate_python(listener.getsockname())
    return port


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
