import socket
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

import httpx2
import pytest
import uvicorn
from fastapi import FastAPI
from music_manager_runtime.errors import UsageError

from beets_manager.interfaces.cli.commands.serve import (
    HOST,
    UvicornControl,
    serve_from,
    server_config,
)
from beets_manager.interfaces.web.models import FolderList
from beets_manager.interfaces.web.security import CSP
from beets_manager.workflows.codes import ExitCode
from tests.interfaces.cli.harness import Harness
from tests.interfaces.web.fixtures import environment
from tests.interfaces.web.harness import WAIT_SECONDS, key

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from tests.beets_env import BeetsEnv

DYNAMIC_PORTS = range(49152, 65536)
# A port that an unprivileged process cannot bind.
PRIVILEGED_PORT = 1


@dataclass(frozen=True, slots=True)
class Probe:
    """A request to the served app; ``{origin}`` in a header is the app's origin."""

    method: str
    path: str
    headers: Mapping[str, str]
    status: int


FOREIGN = "http://evil.example"
JSON = "application/json"
PROBES: dict[str, Probe] = {
    "page": Probe("GET", "/", {}, 200),
    "api": Probe("GET", "/api/folders", {}, 200),
    "asset": Probe("GET", "/assets/app.js", {}, 200),
    "missing": Probe("GET", "/nowhere", {}, 404),
    "foreign-host": Probe("GET", "/", {"host": "evil.example"}, 400),
    "no-origin": Probe("POST", "/api/run/stop", {"content-type": JSON}, 403),
    "foreign-origin": Probe(
        "POST", "/api/run/stop", {"content-type": JSON, "origin": FOREIGN}, 403
    ),
    "not-json": Probe(
        "POST",
        "/api/run/stop",
        {"content-type": "text/plain", "origin": "{origin}"},
        415,
    ),
    "preflight": Probe(
        "OPTIONS",
        "/api/folders",
        {"origin": FOREIGN, "access-control-request-method": "POST"},
        405,
    ),
}


def test_the_server_binds_loopback_only_ignores_proxy_headers_and_bounds_a_stop() -> (
    None
):
    config = server_config(FastAPI(), 9000)
    assert (
        config.host,
        config.port,
        config.proxy_headers,
        config.timeout_graceful_shutdown,
    ) == ("127.0.0.1", 9000, False, 3)


def test_a_restart_stops_the_bound_server() -> None:
    server = uvicorn.Server(server_config(FastAPI(), 9000))
    control = UvicornControl()
    control.bind(server)
    before = control.stopping()
    control.restart()
    assert (before, server.should_exit, control.stopping(), control.restarting) == (
        False,
        True,
        True,
        True,
    )


def test_serving_an_unbuilt_app_is_a_usage_error(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    with pytest.raises(UsageError):
        _ = harness.run(lambda ctx: serve_from(ctx, tmp_path / "static", None))


def _free_port() -> int:
    """Return the first port of the dynamic range that nothing listens on."""
    for port in DYNAMIC_PORTS:
        with socket.socket() as probe:
            try:
                probe.bind((HOST, port))
            except OSError:
                continue
            return port
    raise AssertionError(DYNAMIC_PORTS)


def _folders_when_up(client: httpx2.Client) -> FolderList:
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        try:
            response = client.get("/api/folders")
        except httpx2.ConnectError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)
            continue
        return FolderList.model_validate_json(response.content)


@pytest.mark.parametrize("overridden", [False, True], ids=["web.port", "--port"])
def test_the_served_app_lists_the_downloads_and_restarts_for_a_beets_change(
    beets_env: BeetsEnv, tmp_path: Path, *, overridden: bool
) -> None:
    port = _free_port()
    configured = PRIVILEGED_PORT if overridden else port
    seeded = environment(beets_env, tmp_path, f"web.port = {configured}")
    web = seeded.web
    flag = port if overridden else None
    codes: list[ExitCode] = []

    def serve() -> None:
        codes.append(web.harness.run(lambda ctx: serve_from(ctx, web.static, flag)))

    server = threading.Thread(target=serve)
    server.start()
    origin = f"http://{HOST}:{port}"
    edit = {"path": ["beets", "disabled_plugins"], "value": ["chroma", "fetchart"]}
    with httpx2.Client(base_url=origin, headers={"origin": origin}) as client:
        listed = _folders_when_up(client)
        saved = client.put("/api/settings", json={"edits": [edit]})
    server.join(WAIT_SECONDS)
    assert ([row.id for row in listed.rows], saved.json(), codes) == (
        [key(folder) for folder in seeded.folders.listed()],
        {"restart": True},
        [ExitCode.RESTART],
    )


def _refused(address: tuple[str, int]) -> bool:
    """Return whether nothing listens on ``address``."""
    try:
        with socket.create_connection(address, timeout=WAIT_SECONDS):
            return False
    except ConnectionRefusedError:
        return True


def _observe(
    client: httpx2.Client, probe: Probe, origin: str
) -> tuple[int, bool, bool, list[str]]:
    headers = {
        name: value.format(origin=origin) for name, value in probe.headers.items()
    }
    content = b"{}" if probe.method == "POST" else None
    response = client.request(
        probe.method, probe.path, headers=headers, content=content
    )
    received = response.headers
    return (
        response.status_code,
        received.get("content-security-policy") == CSP,
        "server" in received,
        [
            name
            for name, _ in received.multi_items()
            if name.startswith("access-control-")
        ],
    )


def test_the_served_app_refuses_foreign_requests_and_listens_on_127_0_0_1_only(
    beets_env: BeetsEnv, tmp_path: Path
) -> None:
    port = _free_port()
    web = environment(beets_env, tmp_path, f"web.port = {port}").web
    codes: list[ExitCode] = []

    def serve() -> None:
        codes.append(web.harness.run(lambda ctx: serve_from(ctx, web.static, None)))

    server = threading.Thread(target=serve)
    server.start()
    origin = f"http://{HOST}:{port}"
    edit = {"path": ["beets", "disabled_plugins"], "value": ["chroma", "fetchart"]}
    with httpx2.Client(base_url=origin) as client:
        _ = _folders_when_up(client)
        observed = {
            name: _observe(client, probe, origin) for name, probe in PROBES.items()
        }
        refused = _refused(("127.0.0.2", port))
        _ = client.put(
            "/api/settings", json={"edits": [edit]}, headers={"origin": origin}
        )
    server.join(WAIT_SECONDS)
    assert (observed, refused, codes) == (
        {name: (probe.status, True, False, []) for name, probe in PROBES.items()},
        True,
        [ExitCode.RESTART],
    )
