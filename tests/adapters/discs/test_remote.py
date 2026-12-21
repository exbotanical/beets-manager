from dataclasses import dataclass, field
from http.client import HTTPException
from typing import TYPE_CHECKING

import pytest

from beets_manager.adapters.discs.remote import HttpsDiscDatabases
from beets_manager.core.discs.databases import (
    AccurateRipTrack,
    DiscDatabaseError,
    parse_ctdb,
)
from tests.core.discs import amos

if TYPE_CHECKING:
    from collections.abc import Mapping

AMOS_TOC_TEXT = amos.CTDB_ENTRY.toc
ACCURATERIP_GET = f"www.accuraterip.com /accuraterip/{amos.ACCURATERIP_PATH}"
CTDB_GET = (
    "db.cue.tools /lookup2.php?version=3&ctdb=1&metadata=none&fuzzy=1"
    f"&toc={AMOS_TOC_TEXT}"
)


@dataclass
class FakeResponse:
    status: int
    body: bytes

    def read(self) -> bytes:
        return self.body


@dataclass
class FakeConnection:
    """Answers every request with ``response``, or raises ``error``."""

    host: str
    response: FakeResponse
    error: Exception | None
    requests: list[str]
    closed: list[str]

    def request(self, method: str, url: str, *, headers: Mapping[str, str]) -> None:
        self.requests.append(f"{method} {self.host} {url} {headers['User-Agent']}")
        if self.error is not None:
            raise self.error

    def getresponse(self) -> FakeResponse:
        return self.response

    def close(self) -> None:
        self.closed.append(self.host)


@dataclass
class Network:
    """Connects to fake hosts whose answers are by host, on a fake clock."""

    answers: Mapping[str, FakeResponse] = field(default_factory=dict[str, FakeResponse])
    error: Exception | None = None
    requests: list[str] = field(default_factory=list[str])
    closed: list[str] = field(default_factory=list[str])
    now: float = 100.0
    slept: list[float] = field(default_factory=list[float])

    def connect(self, host: str) -> FakeConnection:
        response = self.answers.get(host, FakeResponse(200, b""))
        return FakeConnection(host, response, self.error, self.requests, self.closed)

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds

    def databases(self) -> HttpsDiscDatabases:
        return HttpsDiscDatabases(self.connect, lambda: self.now, self.sleep)


def test_accuraterip_answers_with_the_dbar_file_of_the_toc() -> None:
    network = Network({"www.accuraterip.com": FakeResponse(200, amos.DBAR)})
    entries = network.databases().accuraterip(amos.TOC)
    assert (entries, network.requests, network.closed) == (
        (tuple(AccurateRipTrack(1, crc) for crc in amos.ACCURATERIP_V2),),
        [f"GET {ACCURATERIP_GET} beets-manager"],
        ["www.accuraterip.com"],
    )


def test_ctdb_answers_with_its_entries_of_the_toc() -> None:
    network = Network({"db.cue.tools": FakeResponse(200, amos.CTDB_ANSWER)})
    entries = network.databases().ctdb(amos.TOC)
    assert (entries, network.requests) == (
        (amos.CTDB_ENTRY,),
        [f"GET {CTDB_GET} beets-manager"],
    )


def test_a_database_without_an_entry_answers_404() -> None:
    network = Network(
        {
            "www.accuraterip.com": FakeResponse(404, b""),
            "db.cue.tools": FakeResponse(404, b"Not Found"),
        }
    )
    databases = network.databases()
    assert (databases.accuraterip(amos.TOC), databases.ctdb(amos.TOC)) == (None, None)


@pytest.mark.parametrize(
    ("network", "message"),
    [
        (
            Network({"db.cue.tools": FakeResponse(503, b"")}),
            "CTDB answered with HTTP status 503",
        ),
        (Network(error=TimeoutError("timed out")), "CTDB did not answer: timed out"),
        (
            Network(error=HTTPException("bad status line")),
            "CTDB did not answer: bad status line",
        ),
        (
            Network({"db.cue.tools": FakeResponse(200, b"<ctdb")}),
            "CTDB sent an answer that is not its XML",
        ),
    ],
    ids=["503", "timeout", "protocol", "malformed"],
)
def test_a_database_that_does_not_answer_raises(network: Network, message: str) -> None:
    with pytest.raises(DiscDatabaseError) as raised:
        _ = network.databases().ctdb(amos.TOC)
    assert (str(raised.value), network.closed) == (message, ["db.cue.tools"])


def test_accuraterip_requests_start_half_a_second_apart() -> None:
    missing = FakeResponse(404, b"")
    network = Network({"www.accuraterip.com": missing, "db.cue.tools": missing})
    databases = network.databases()
    _ = databases.accuraterip(amos.TOC)
    network.now += 0.2
    _ = databases.accuraterip(amos.TOC)
    network.now += 2
    _ = databases.accuraterip(amos.TOC)
    _ = databases.ctdb(amos.TOC)
    assert network.slept == [pytest.approx(0.3)]


@pytest.mark.parametrize(
    "document",
    [
        b'<ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#"><entry id="1" /></ctdb>',
        (
            b'<!DOCTYPE ctdb [<!ENTITY e "x">]>'
            b'<ctdb xmlns="http://db.cuetools.net/ns/mmd-1.0#">&e;</ctdb>'
        ),
    ],
    ids=["missing-attributes", "entity"],
)
def test_a_ctdb_answer_that_is_not_its_xml_is_an_error(document: bytes) -> None:
    with pytest.raises(DiscDatabaseError):
        _ = parse_ctdb(document)
