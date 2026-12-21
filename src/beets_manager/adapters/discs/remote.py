import time
from dataclasses import dataclass, field
from http import HTTPStatus
from http.client import HTTPException, HTTPSConnection
from typing import TYPE_CHECKING, Protocol

from beets_manager.core.discs.databases import (
    DiscDatabaseError,
    accuraterip_path,
    ctdb_toc,
    parse_accuraterip,
    parse_ctdb,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from beets_manager.core.discs.databases import AccurateRipEntry, CtdbEntry
    from beets_manager.core.discs.toc import Toc

ACCURATERIP_HOST = "www.accuraterip.com"
ACCURATERIP_FOLDER = "/accuraterip/"
CTDB_HOST = "db.cue.tools"
CTDB_LOOKUP = "/lookup2.php?version=3&ctdb=1&metadata=none&fuzzy=1&toc="
TIMEOUT_SECONDS = 30
USER_AGENT = "beets-manager"
# CUETools waits this long between two AccurateRip requests (AccurateRip.cs
# ContactAccurateRip).
ACCURATERIP_INTERVAL_SECONDS = 0.5


class Response(Protocol):
    @property
    def status(self) -> int: ...

    def read(self) -> bytes: ...


class Connection(Protocol):
    def request(self, method: str, url: str, *, headers: Mapping[str, str]) -> None: ...

    def getresponse(self) -> Response: ...

    def close(self) -> None: ...


def https_connection(host: str) -> Connection:
    return HTTPSConnection(host, timeout=TIMEOUT_SECONDS)


@dataclass
class HttpsDiscDatabases:
    """Looks discs up in AccurateRip and CTDB over HTTPS.

    Two AccurateRip requests start at least ACCURATERIP_INTERVAL_SECONDS apart.
    """

    connect: Callable[[str], Connection] = https_connection
    clock: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    _last_accuraterip: float | None = field(default=None, init=False)

    def accuraterip(self, toc: Toc) -> tuple[AccurateRipEntry, ...] | None:
        self._wait_for_accuraterip()
        path = f"{ACCURATERIP_FOLDER}{accuraterip_path(toc)}"
        try:
            data = self._get("AccurateRip", ACCURATERIP_HOST, path)
        finally:
            self._last_accuraterip = self.clock()
        return None if data is None else parse_accuraterip(data)

    def ctdb(self, toc: Toc) -> tuple[CtdbEntry, ...] | None:
        data = self._get("CTDB", CTDB_HOST, f"{CTDB_LOOKUP}{ctdb_toc(toc)}")
        return None if data is None else parse_ctdb(data)

    def _wait_for_accuraterip(self) -> None:
        if self._last_accuraterip is None:
            return
        waited = self.clock() - self._last_accuraterip
        if waited < ACCURATERIP_INTERVAL_SECONDS:
            self.sleep(ACCURATERIP_INTERVAL_SECONDS - waited)

    def _get(self, database: str, host: str, path: str) -> bytes | None:
        """Return the body of a GET of ``path`` on ``host``; None for 404."""
        connection = self.connect(host)
        try:
            connection.request("GET", path, headers={"User-Agent": USER_AGENT})
            response = connection.getresponse()
            body = response.read()
        except (OSError, HTTPException) as error:
            message = f"{database} did not answer: {error}"
            raise DiscDatabaseError(message) from None
        finally:
            connection.close()
        if response.status == HTTPStatus.NOT_FOUND:
            return None
        if response.status != HTTPStatus.OK:
            message = f"{database} answered with HTTP status {response.status}"
            raise DiscDatabaseError(message)
        return body
