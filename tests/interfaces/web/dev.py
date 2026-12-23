"""Serves the web app's API on the fixture environment, for the Vite dev server.

``python -m tests.interfaces.web.dev`` builds the environment of
``tests.interfaces.web.fixtures`` in a new temporary directory, which it deletes when
it stops, and serves the API on 127.0.0.1:8339. Its Origin check admits the pages of
the Vite dev server as well as its own.
"""

import dataclasses
import logging
import sys
import tempfile
from pathlib import Path

import pytest
from music_manager_runtime.signals import ShutdownController
from music_manager_runtime.testing import isolate_environment

from beets_manager.interfaces.cli.commands.serve import UvicornControl, serve_app
from beets_manager.interfaces.web.app import create_app
from beets_manager.interfaces.web.security import own_hosts, own_origins
from tests.beets_env import BeetsEnv
from tests.interfaces.web.fixtures import DEV_PACE, environment

API_PORT = 8339
# The port of the Vite dev server, which web/vite.config.ts sets.
VITE_PORT = 5173


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(name)s: %(message)s")
    # Records the signal that uvicorn raises again once it has stopped, which would
    # otherwise end the process before it deletes the directory.
    signals = ShutdownController(lambda _: None)
    with (
        signals.installed(),
        tempfile.TemporaryDirectory(prefix="beets-manager-dev-") as directory,
        pytest.MonkeyPatch.context() as patch,
    ):
        root = Path(directory)
        isolate_environment(patch, root)
        env = BeetsEnv.create(root, patch, root / "template.db")
        web = environment(env, root, f"web.port = {API_PORT}", pace=DEV_PACE).web
        control = UvicornControl()
        services = dataclasses.replace(web.services(), control=control, port=API_PORT)
        host = services.settings.load().web.host
        origins = own_origins(API_PORT, host) | own_origins(VITE_PORT, host)
        app = create_app(services, web.static, origins, own_hosts(host))
        return serve_app(app, services, control)


if __name__ == "__main__":
    sys.exit(main())
