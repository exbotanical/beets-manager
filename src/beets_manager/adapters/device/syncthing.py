from dataclasses import dataclass
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from typing import TYPE_CHECKING, ClassVar, Protocol
from urllib.parse import urlencode

from defusedxml.ElementTree import ParseError, fromstring
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from beets_manager.common.errors import DeviceError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from pathlib import Path

# A status request answers at once; a scan request answers when the scan ends.
REQUEST_TIMEOUT_SECONDS = 30
LOOPBACK = "127.0.0.1"


class Response(Protocol):
    @property
    def status(self) -> int: ...

    def read(self) -> bytes: ...


class Connection(Protocol):
    def request(self, method: str, url: str, *, headers: Mapping[str, str]) -> None: ...

    def getresponse(self) -> Response: ...

    def close(self) -> None: ...


def http_connection(host: str, port: int, timeout: float | None) -> Connection:
    return HTTPConnection(host, port, timeout=timeout)


@dataclass(frozen=True, slots=True)
class GuiAccess:
    host: str
    port: int
    api_key: str


class FolderCompletion(BaseModel):
    """How much of a folder a remote device has, as the local Syncthing sees it."""

    model_config: ClassVar[ConfigDict] = ConfigDict(frozen=True, extra="ignore")

    completion: float
    need_items: int = Field(alias="needItems")
    need_deletes: int = Field(alias="needDeletes")

    @property
    def complete(self) -> bool:
        """Whether the device has the global version of every file and deletion."""
        return self.need_items == 0 and self.need_deletes == 0


def gui_access(config: Path) -> GuiAccess:
    """Return the address and the API key of the GUI that ``config`` configures.

    Only a GUI over plain HTTP is supported, the default of a GUI that listens on
    the loopback interface.
    """
    try:
        gui = fromstring(config.read_bytes()).find("gui")
    except (OSError, ParseError) as error:
        message = f"{config}: cannot read the Syncthing configuration: {error}"
        raise DeviceError(message) from None
    address = None if gui is None else gui.findtext("address")
    api_key = None if gui is None else gui.findtext("apikey")
    if gui is None or not address or not api_key:
        message = f"{config}: the gui section has no address or no apikey"
        raise DeviceError(message)
    if gui.get("tls") == "true":
        message = f"{config}: the GUI uses TLS; set it to plain HTTP on {LOOPBACK}"
        raise DeviceError(message)
    host, _, port = address.rpartition(":")
    host = host.strip("[]")
    if not port.isdigit():
        message = f"{config}: the GUI address {address} has no port"
        raise DeviceError(message)
    return GuiAccess(host, int(port), api_key)


@dataclass(frozen=True, slots=True)
class SyncthingApi:
    """The REST API of the Syncthing on this computer."""

    access: GuiAccess
    connect: Callable[[str, int, float | None], Connection] = http_connection

    def scan(self, folder: str) -> None:
        """Scan ``folder``; return when the scan has ended."""
        _ = self._request("POST", "/rest/db/scan", {"folder": folder}, timeout=None)

    def completion(self, folder: str, device: str) -> FolderCompletion:
        query = {"folder": folder, "device": device}
        body = self._request(
            "GET", "/rest/db/completion", query, timeout=REQUEST_TIMEOUT_SECONDS
        )
        try:
            return FolderCompletion.model_validate_json(body)
        except ValidationError as error:
            message = f"Syncthing answered an unexpected completion: {error}"
            raise DeviceError(message) from None

    def _request(
        self,
        method: str,
        path: str,
        query: Mapping[str, str],
        *,
        timeout: float | None,
    ) -> bytes:
        connection = self.connect(self.access.host, self.access.port, timeout)
        url = f"{path}?{urlencode(query)}"
        try:
            connection.request(method, url, headers={"X-API-Key": self.access.api_key})
            response = connection.getresponse()
            body = response.read()
        except (OSError, HTTPException) as error:
            message = f"Syncthing did not answer {method} {path}: {error}"
            raise DeviceError(message) from None
        finally:
            connection.close()
        if response.status != HTTPStatus.OK:
            detail = body.decode(errors="replace").strip()
            message = (
                f"Syncthing answered {method} {path} with {response.status}: {detail}"
            )
            raise DeviceError(message)
        return body
