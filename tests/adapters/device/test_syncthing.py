from dataclasses import dataclass, field
from http.client import HTTPException
from typing import TYPE_CHECKING

import pytest

from beets_manager.adapters.device.syncthing import (
    GuiAccess,
    SyncthingApi,
    gui_access,
)
from beets_manager.common.errors import DeviceError

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

KEY = "abcdefghijklmnopqrstuvwxyz012345"
ACCESS = GuiAccess("127.0.0.1", 8384, KEY)
COMPLETE = b'{"completion":100,"needItems":0,"needDeletes":0,"needBytes":0}'


def _gui(address: str, *, key: str = KEY, attributes: str = "") -> str:
    apikey = f"<apikey>{key}</apikey>" if key else ""
    return f"<gui{attributes}><address>{address}</address>{apikey}</gui>"


def _config(tmp_path: Path, gui: str) -> Path:
    path = tmp_path / "config.xml"
    _ = path.write_text(f'<configuration version="51">{gui}<options/></configuration>')
    return path


@pytest.mark.parametrize(
    ("gui", "expected"),
    [
        (
            _gui("127.0.0.1:8384", attributes=' enabled="true" tls="false"'),
            ACCESS,
        ),
        (
            _gui("[::1]:9000", attributes=' enabled="true"'),
            GuiAccess("::1", 9000, KEY),
        ),
    ],
    ids=["ipv4", "ipv6 without tls attribute"],
)
def test_gui_access(tmp_path: Path, gui: str, expected: GuiAccess) -> None:
    assert gui_access(_config(tmp_path, gui)) == expected


@pytest.mark.parametrize(
    "gui",
    [
        _gui("127.0.0.1:8384", attributes=' tls="true"'),
        _gui("127.0.0.1:8384", key=""),
        _gui("127.0.0.1"),
        "",
        "<gui><unclosed></gui>",
    ],
    ids=["tls", "no key", "no port", "no gui", "malformed"],
)
def test_gui_access_rejects(tmp_path: Path, gui: str) -> None:
    with pytest.raises(DeviceError):
        _ = gui_access(_config(tmp_path, gui))


def test_gui_access_rejects_a_missing_file(tmp_path: Path) -> None:
    with pytest.raises(DeviceError):
        _ = gui_access(tmp_path / "absent.xml")


@dataclass
class FakeResponse:
    status: int
    body: bytes

    def read(self) -> bytes:
        return self.body


@dataclass
class FakeConnection:
    """Answers each request with ``status`` and ``body``, or raises ``error``."""

    status: int = 200
    body: bytes = b""
    error: Exception | None = None
    requests: list[tuple[str, str, str]] = field(
        default_factory=list[tuple[str, str, str]]
    )
    timeouts: list[float | None] = field(default_factory=list[float | None])
    closed: bool = False

    def connect(self, _host: str, _port: int, timeout: float | None) -> FakeConnection:
        self.timeouts.append(timeout)
        return self

    def request(self, method: str, url: str, *, headers: Mapping[str, str]) -> None:
        if self.error is not None:
            raise self.error
        self.requests.append((method, url, headers["X-API-Key"]))

    def getresponse(self) -> FakeResponse:
        return FakeResponse(self.status, self.body)

    def close(self) -> None:
        self.closed = True


def test_scan_waits_for_the_scan_without_a_timeout() -> None:
    connection = FakeConnection()
    SyncthingApi(ACCESS, connection.connect).scan("m21")
    assert connection.requests == [("POST", "/rest/db/scan?folder=m21", KEY)]
    assert connection.timeouts == [None]
    assert connection.closed


@pytest.mark.parametrize(
    ("body", "complete"),
    [
        (COMPLETE, True),
        (b'{"completion":97.9,"needItems":126,"needDeletes":0}', False),
        (b'{"completion":100,"needItems":0,"needDeletes":4}', False),
    ],
    ids=["complete", "files to go", "deletions to go"],
)
def test_completion(*, body: bytes, complete: bool) -> None:
    connection = FakeConnection(body=body)
    state = SyncthingApi(ACCESS, connection.connect).completion("m21", "DEVICE-ID")
    assert state.complete is complete
    assert connection.requests == [
        ("GET", "/rest/db/completion?folder=m21&device=DEVICE-ID", KEY)
    ]


@pytest.mark.parametrize(
    "connection",
    [
        FakeConnection(status=500, body=b"folder paused"),
        FakeConnection(error=ConnectionRefusedError()),
        FakeConnection(error=HTTPException()),
        FakeConnection(body=b'{"completion": "full"}'),
    ],
    ids=["status", "refused", "http error", "unexpected body"],
)
def test_completion_fails(connection: FakeConnection) -> None:
    with pytest.raises(DeviceError):
        _ = SyncthingApi(ACCESS, connection.connect).completion("m21", "DEVICE-ID")
